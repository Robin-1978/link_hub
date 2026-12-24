// GitHub receives no binding information. Only the installed signing identity can upgrade Link.
import 'dart:convert';
import 'dart:io';

import 'package:crypto/crypto.dart';

import 'identity.dart';

const _repo = 'Robin-1978/link_hub';
const _maxApkBytes = 100 * 1024 * 1024;
const _timeout = Duration(seconds: 15);

class AppRelease {
  AppRelease(this.tag, this.code, this.size, this.sha, this.uri);
  final String tag, sha;
  final int code, size;
  final Uri uri;

  static AppRelease? newest(List<dynamic> releases, String abi, int installed) {
    if (!['arm64-v8a', 'x86_64'].contains(abi)) {
      throw const LinkError('尚无适用于该设备架构的安装包');
    }
    final pattern = RegExp(
      '^link-app-([0-9]{1,10})-${RegExp.escape(abi)}\\.apk\$',
    );
    AppRelease? best;
    for (final release in releases.whereType<Json>()) {
      final tag = release['tag_name'];
      if (tag is! String ||
          !RegExp(r'^link-app-v[0-9][0-9a-zA-Z._+-]{0,63}$').hasMatch(tag) ||
          release['draft'] != false ||
          release['prerelease'] != false ||
          release['assets'] is! List) {
        continue;
      }
      for (final asset in (release['assets'] as List).whereType<Json>()) {
        final name = asset['name'];
        if (name is! String || asset['state'] != 'uploaded') continue;
        final match = pattern.firstMatch(name);
        if (match == null) continue;
        final code = int.parse(match[1]!);
        if (code <= (best?.code ?? installed)) continue;
        final digest = asset['digest'];
        final size = asset['size'];
        if (digest is! String ||
            !RegExp(r'^sha256:[0-9a-f]{64}$').hasMatch(digest) ||
            size is! int ||
            size <= 0 ||
            size > _maxApkBytes) {
          throw const LinkError('GitHub 发布包缺少有效的大小或 SHA-256 摘要');
        }
        // Never follow an arbitrary URL supplied in release notes or an asset.
        final url = Uri.https(
          'github.com',
          '/$_repo/releases/download/$tag/$name',
        );
        best = AppRelease(tag, code, size, digest.substring(7), url);
      }
    }
    return best;
  }

  static Future<HttpClientResponse> _get(HttpClient client, Uri uri) async {
    for (var i = 0; i < 4; i++) {
      if (uri.scheme != 'https' ||
          uri.userInfo.isNotEmpty ||
          uri.port != 443 ||
          ![
            'api.github.com',
            'github.com',
            'release-assets.githubusercontent.com',
            'objects.githubusercontent.com',
          ].contains(uri.host)) {
        throw const LinkError('更新地址不受信任');
      }
      final request = await client.getUrl(uri).timeout(_timeout);
      request.followRedirects = false;
      final response = await request.close().timeout(_timeout);
      if (response.statusCode == 200) return response;
      final location = response.headers.value(HttpHeaders.locationHeader);
      if (!response.isRedirect || location == null) break;
      uri = uri.resolve(location);
      await response.drain<void>().timeout(_timeout);
    }
    throw const LinkError('暂时无法访问 GitHub Releases，请稍后再试');
  }

  static Future<AppRelease?> check(String abi, int installed) async {
    final client = HttpClient()..connectionTimeout = _timeout;
    try {
      final response = await _get(
        client,
        Uri.https('api.github.com', '/repos/$_repo/releases', {
          'per_page': '50',
        }),
      );
      final bytes = <int>[];
      await for (final chunk in response.timeout(_timeout)) {
        if (bytes.length + chunk.length > 4 * 1024 * 1024) {
          throw const LinkError('版本列表过大');
        }
        bytes.addAll(chunk);
      }
      return newest(jsonDecode(utf8.decode(bytes)) as List, abi, installed);
    } finally {
      client.close(force: true);
    }
  }

  Future<void> save(
    Stream<List<int>> source,
    File file,
    void Function(double) progress,
  ) async {
    final partial = File('${file.path}.part');
    await file.parent.create(recursive: true);
    try {
      final sink = await partial.open(mode: FileMode.write);
      int written = 0;
      try {
        await for (final chunk in source.timeout(_timeout)) {
          written += chunk.length;
          if (written > size) throw const LinkError('安装包大小异常');
          await sink.writeFrom(chunk);
          progress(written / size);
        }
      } finally {
        await sink.close();
      }
      if (written != size ||
          (await sha256.bind(partial.openRead()).first).toString() != sha) {
        throw const LinkError('安装包不完整或摘要不匹配');
      }
      await partial.rename(file.path);
    } finally {
      if (await partial.exists()) await partial.delete();
    }
  }

  Future<void> download(File file, void Function(double) progress) async {
    final client = HttpClient()..connectionTimeout = _timeout;
    try {
      await save(await _get(client, uri), file, progress);
    } finally {
      client.close(force: true);
    }
  }
}
