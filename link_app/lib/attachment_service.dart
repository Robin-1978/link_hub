import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:crypto/crypto.dart';
import 'package:flutter/services.dart';
import 'package:path_provider/path_provider.dart';

import 'identity.dart';
import 'wire.dart';

typedef AttachmentCall = Future<Json> Function(String method, Json params);

/// Owns chunked attachment transfer and the verified local copy. NodeSession
/// only supplies the authenticated call and online predicate.
class AttachmentService {
  AttachmentService({required this.call, required this.online});
  static const _files = MethodChannel('dev.linkhub.link_app/files');
  final AttachmentCall call;
  final bool Function() online;

  Future<Json> upload(
    File file, {
    String? mime,
    void Function(int done, int total)? onProgress,
  }) async {
    final size = await file.length();
    if (size == 0 || size > 32 * 1024 * 1024) {
      throw const LinkError('附件大小需要在 1 字节至 32 MiB 之间');
    }
    final name = file.uri.pathSegments.last;
    final digest = await sha256.bind(file.openRead()).first;
    final metadata = <String, dynamic>{
      'id': sha256
          .convert(utf8.encode(randomToken()))
          .toString()
          .substring(0, 32),
      'name': name,
      'mime': mime ?? _mime(name),
      'size': size,
      'sha256': digest.toString(),
    };
    var offset = 0;
    final input = await file.open();
    try {
      while (offset < size) {
        final data = await input.read(min(48 * 1024, size - offset));
        if (data.isEmpty) throw const LinkError('附件读取提前结束');
        final end = offset + data.length;
        final result = await call(Wire.attachmentPut, {
          ...metadata,
          'offset': offset,
          'data': base64Encode(data),
          'complete': end == size,
        });
        if (result['nextOffset'] != end) {
          throw const LinkError('附件上传偏移未推进');
        }
        offset = end;
        onProgress?.call(offset, size);
      }
    } finally {
      await input.close();
    }
    return metadata;
  }

  Future<File> ensure(
    Json attachment, {
    void Function(int done, int total)? onProgress,
  }) async {
    final documents = await getApplicationDocumentsDirectory();
    final directory = Directory('${documents.path}/attachments');
    await directory.create(recursive: true);
    final id = attachment['id'] as String;
    final name = _safeName(attachment['name'] as String? ?? '附件');
    final destination = File('${directory.path}/$id-$name');
    final part = File('${destination.path}.part');
    if (await _validCopy(destination, attachment)) {
      final size = (attachment['size'] as num).toInt();
      onProgress?.call(size, size);
      return destination;
    }
    if (!online()) throw const LinkError('节点离线');
    var offset = 0;
    IOSink? output;
    try {
      output = part.openWrite(mode: FileMode.write);
      while (true) {
        final chunk = await call(Wire.attachmentRead, {
          'id': id,
          'offset': offset,
          'limit': 48 * 1024,
        });
        if (chunk['attachment'] is! Json ||
            !_same(chunk['attachment'] as Json, attachment) ||
            chunk['offset'] != offset) {
          throw const LinkError('附件元数据或偏移无效');
        }
        final data = base64Decode(chunk['data'] as String);
        if (chunk['nextOffset'] != offset + data.length) {
          throw const LinkError('附件下载偏移未推进');
        }
        output.add(data);
        offset += data.length;
        onProgress?.call(offset, (attachment['size'] as num).toInt());
        if (chunk['complete'] == true) break;
      }
      await output.flush();
      await output.close();
      output = null;
      if (offset != attachment['size'] ||
          (await sha256.bind(part.openRead()).first).toString() !=
              attachment['sha256']) {
        throw const LinkError('附件校验失败，文件已丢弃');
      }
      if (await destination.exists()) await destination.delete();
      await part.rename(destination.path);
      return destination;
    } catch (_) {
      await output?.close();
      await part.delete().catchError((_) => part);
      rethrow;
    }
  }

  Future<String> download(
    Json attachment, {
    void Function(int done, int total)? onProgress,
  }) async {
    final file = await ensure(attachment, onProgress: onProgress);
    if (!Platform.isAndroid) return file.path;
    final location = await _files.invokeMethod<String>('exportAttachment', {
      'path': file.path,
      'id': attachment['id'],
      'name': _safeName(attachment['name'] as String? ?? '附件'),
      'mime': attachment['mime'] as String? ?? 'application/octet-stream',
      'sha256': attachment['sha256'],
    });
    if (location == null || location.isEmpty) {
      throw const LinkError('无法确认系统下载目录中的附件');
    }
    return location;
  }

  Future<void> open(Json attachment) async {
    final file = await ensure(attachment);
    if (!Platform.isAndroid) return;
    await _files.invokeMethod<void>('openAttachment', {
      'path': file.path,
      'mime': attachment['mime'] as String? ?? 'application/octet-stream',
    });
  }

  static Future<bool> _validCopy(File file, Json attachment) async {
    try {
      if (!await file.exists() ||
          await file.length() != (attachment['size'] as num).toInt()) {
        return false;
      }
      final digest = await sha256.bind(file.openRead()).first;
      return digest.toString() == attachment['sha256'];
    } catch (_) {
      return false;
    }
  }

  static String _safeName(String name) {
    final clean = name.replaceAll(RegExp(r'[/\\]'), '_').trim();
    return clean.isEmpty || clean == '.' || clean == '..' ? '附件' : clean;
  }

  static bool _same(Json a, Json b) =>
      a['id'] == b['id'] &&
      a['name'] == b['name'] &&
      a['mime'] == b['mime'] &&
      a['size'] == b['size'] &&
      a['sha256'] == b['sha256'];

  static String _mime(String name) {
    final lower = name.toLowerCase();
    if (lower.endsWith('.png')) return 'image/png';
    if (lower.endsWith('.jpg') || lower.endsWith('.jpeg')) return 'image/jpeg';
    if (lower.endsWith('.gif')) return 'image/gif';
    if (lower.endsWith('.webp')) return 'image/webp';
    if (lower.endsWith('.txt')) return 'text/plain';
    if (lower.endsWith('.pdf')) return 'application/pdf';
    if (lower.endsWith('.json')) return 'application/json';
    return 'application/octet-stream';
  }
}
