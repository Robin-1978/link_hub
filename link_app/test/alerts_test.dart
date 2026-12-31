import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:link_app/alerts.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const channel = MethodChannel('dev.linkhub.link_app/alerts');
  final messenger =
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  tearDown(() => messenger.setMockMethodCallHandler(channel, null));

  test(
    'one tap target per share, no job contents or private path in a notification',
    () async {
      final calls = <Map>[];
      messenger.setMockMethodCallHandler(channel, (call) async {
        if (call.method == 'post') calls.add(call.arguments as Map);
        return null;
      });
      for (final kind in ['permission', 'finished', 'unsupported']) {
        await WorkAlerts.post('device', {
          'kind': kind,
          'share': 'test-share',
          'title': 'private',
          'verification': 'private proof',
          'directory': '/private',
        }, true);
      }
      expect(calls, hasLength(2));
      expect(calls.first['key'], calls.last['key']);
      expect(calls.first['key'], isNot(contains('test-share')));
      expect(calls.toString(), isNot(contains('private')));
      expect(jsonDecode(calls.first['target']), {
        'device': 'device',
        'share': 'test-share',
      });
      expect(calls.last['title'], 'A turn has ended');
    },
  );

  test('a malformed launch intent is ignored', () async {
    messenger.setMockMethodCallHandler(
      channel,
      (call) async => '{"device":true}',
    );
    expect(await WorkAlerts.take(), isNull);
  });
}
