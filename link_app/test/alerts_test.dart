import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:link_app/alerts.dart';

import 'package:link_app/identity.dart';
import 'package:link_app/session.dart';
import 'package:link_app/wire.dart';
import 'app_test.dart' show FakeNode, question, peer, ticket;

class AlertNode extends FakeNode {
  final items = <Json>[question];
  @override
  Future<Json> call(String method, [Json params = const {}]) async {
    if (method == Wire.messageList && params['peer'] == peer) {
      return {'events': items, 'nextBefore': null};
    }
    return super.call(method, params);
  }
}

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

  test(
    'separate direct reminders have private, distinct tap targets',
    () async {
      final calls = <Map>[];
      messenger.setMockMethodCallHandler(channel, (call) async {
        if (call.method == 'post') calls.add(call.arguments as Map);
        return null;
      });
      for (final id in ['event1', 'event2', 'event2']) {
        await WorkAlerts.post('device', {
          'kind': 'message',
          'agent': 'robin',
          'peer': peer,
          'eventId': id,
          'text': 'private',
        }, false);
      }
      expect(calls.first['title'], '收到 Agent 提醒');
      expect(calls.first['key'], isNot(calls.last['key']));
      expect(calls[1]['key'], calls.last['key']);
      expect(calls.toString(), isNot(contains('private')));
      expect(jsonDecode(calls.first['target']), {
        'device': 'device',
        'agent': 'robin',
        'peer': peer,
        'eventId': 'event1',
      });
    },
  );

  test(
    'recover only explicit one-way personal reminders on reconnect',
    () async {
      final alerts = <Json>[];
      Json message(String id, String policy) => {
        ...question,
        'eventId': id,
        'caseId': null,
        'kind': 'message',
        'responsePolicy': policy,
        'work': {'type': 'message', 'state': 'received', 'threadId': 'th1'},
      };
      final first = AlertNode()
        ..admin = {'identities': <Json>[]}
        ..items.add(message('old', 'none'));
      final second = AlertNode()
        ..admin = first.admin
        ..items.addAll([
          first.items.last,
          message('new', 'none'),
          message('chat', 'required'),
          {...message('answer', 'none'), 'replyTo': 'old'},
        ]);
      final clients = [first, second];
      final node = NodeSession(
        Device(
          Endpoint({...ticket(), 'admin': true}),
          '-----BEGIN CERTIFICATE-----\nAQID\n-----END CERTIFICATE-----',
          'key',
          'route',
          pending: false,
        ),
        connect: (_) async => clients.removeAt(0),
        onAlert: (_, hint) => alerts.add(hint),
      );
      addTearDown(node.dispose);
      await node.start();
      expect(alerts, isEmpty);
      first.done.complete(const LinkError('closed'));
      await Future<void>.delayed(Duration.zero);
      await node.start();
      expect(alerts, [
        {'kind': 'message', 'agent': 'robin', 'peer': peer, 'eventId': 'new'},
      ]);
    },
  );
  test(
    'reconnect recovers new decisions and personal results once without replaying history',
    () async {
      final alerts = <Json>[];
      final first = AlertNode()
        ..admin = {
          'identities': <Json>[],
          'development': <Json>[
            {'id': 'job', 'state': 'running'},
            {'id': 'approval', 'state': 'running'},
            {'id': 'old', 'state': 'waiting', 'pending': 'same'},
          ],
        };
      final reconnect = AlertNode()
        ..admin = {
          'identities': <Json>[],
          'development': <Json>[
            {'id': 'job', 'state': 'idle'},
            {'id': 'approval', 'state': 'waiting', 'pending': 'new'},
            {'id': 'old', 'state': 'waiting', 'pending': 'same'},
          ],
        };
      reconnect.items.add({
        ...question,
        'eventId': 'q2',
        'text': 'private proof',
        'caseId': 'c2',
        'work': {
          ...question['work'] as Json,
          'id': 'q2',
          'type': 'result',
          'state': 'completed',
        },
      });
      final again = AlertNode()..admin = reconnect.admin;
      again.items.add(reconnect.items.last);
      final clients = [first, reconnect, again];
      final node = NodeSession(
        Device(
          Endpoint({...ticket(), 'admin': true}),
          '-----BEGIN CERTIFICATE-----\nAQID\n-----END CERTIFICATE-----',
          'key',
          'route',
          pending: false,
        ),
        connect: (_) async => clients.removeAt(0),
        onAlert: (_, hint) => alerts.add(hint),
      );
      addTearDown(node.dispose);
      await node.start();
      expect(alerts, isEmpty);
      for (final channel in [first, reconnect]) {
        channel.done.complete(const LinkError('closed'));
        await Future<void>.delayed(Duration.zero);
        await node.start();
        expect(alerts.map((a) => a['kind']), [
          'finished',
          'permission',
          'result',
        ]);
        expect(alerts.last['caseId'], 'c2');
        expect(jsonEncode(alerts), isNot(contains('private proof')));
      }
    },
  );
}
