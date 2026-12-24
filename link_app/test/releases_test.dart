import 'dart:io';

import 'package:crypto/crypto.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:link_app/identity.dart';
import 'package:link_app/releases.dart';

void main() {
  final bytes = [1, 2, 3, 4];
  Json record(
    int version, {
    String abi = 'arm64-v8a',
    String tag = 'link-app-v0.0.1',
    bool prerelease = false,
  }) => {
    'tag_name': tag,
    'prerelease': prerelease,
    'draft': false,
    'assets': [
      <String, dynamic>{
        'name': 'link-app-$version-$abi.apk',
        'state': 'uploaded',
        'size': bytes.length,
        'digest': 'sha256:${sha256.convert(bytes)}',
        'browser_download_url': 'https://untrusted.example/some.apk',
      },
    ],
  };

  test('only newer official Link builds for this ABI are offered', () {
    final list = [
      record(4004, abi: 'x86_64'),
      record(2020, prerelease: true),
      record(2030, tag: 'hub-v0.4.0'),
      record(2005),
      record(2003),
      {...record(2022), 'draft': true},
    ];
    final next = AppRelease.newest(list, 'arm64-v8a', 2004)!;
    expect(next.code, 2005);
    expect(
      next.uri.toString(),
      'https://github.com/Robin-1978/link_hub/releases/download/link-app-v0.0.1/link-app-2005-arm64-v8a.apk',
    );
    expect(AppRelease.newest(list, 'arm64-v8a', 2005), isNull);
    expect(AppRelease.newest(list, 'x86_64', 4004), isNull);
    expect(AppRelease.newest([], 'arm64-v8a', 2002), isNull);
    final broken = record(2005);
    broken['assets'][0]['digest'] = null;
    expect(
      () => AppRelease.newest([broken], 'arm64-v8a', 2002),
      throwsA(isA<LinkError>()),
    );
  });

  test('verify the whole download before handing an APK to Android', () async {
    final dir = await Directory.systemTemp.createTemp('link-update');
    addTearDown(() => dir.delete(recursive: true));
    final apk = File('${dir.path}/link.apk');
    final next = AppRelease.newest([record(2004)], 'arm64-v8a', 2002)!;
    for (final wrong in [
      [1, 2],
      [1, 2, 3, 5],
      [1, 2, 3, 4, 5],
    ]) {
      await expectLater(
        next.save(Stream.value(wrong), apk, (_) {}),
        throwsA(isA<LinkError>()),
      );
      expect(dir.listSync(), isEmpty);
    }
    await next.save(
      Stream.fromIterable([
        [1, 2],
        [3, 4],
      ]),
      apk,
      (_) {},
    );
    expect(await apk.readAsBytes(), bytes);
  });
}
