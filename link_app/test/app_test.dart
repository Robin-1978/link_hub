import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:link_app/channel.dart';
import 'package:link_app/conversation.dart';
import 'package:link_app/identity.dart';
import 'package:link_app/main.dart';
import 'package:link_app/session.dart';
import 'package:link_app/ui.dart';
import 'package:link_app/wire.dart';
import 'package:link_app/workspace.dart';

const peer = 'west/bot';
final question = <String, dynamic>{
  'text': '请提供构建号',
  'kind': 'question',
  'sender': peer,
  'to': 'east/robin',
  'delivery': 'received',
  'eventId': 'q1',
  'threadId': 'th1',
  'caseId': 'case1',
  'createdAt': 1700000000,
};
Json ticket() {
  final examples = jsonDecode(
    File('../protocol/examples/device-v1.json').readAsStringSync(),
  );
  final data = examples['frames']['invitation'] as Json;
  data['expires'] = DateTime.now().millisecondsSinceEpoch ~/ 1000 + 300;
  return data;
}

class FakeNode implements Channel {
  final changed = StreamController<void>.broadcast();
  final done = Completer<LinkError>();
  final writes = <Json>[];
  final methods = <String>[];
  bool writable = true, dropReceipt = false;
  String self = 'east/robin';
  int revision = 1;
  @override
  Stream<void> get changes => changed.stream;
  @override
  Future<LinkError> get closed => done.future;
  @override
  void close() {
    if (!done.isCompleted) done.complete(const LinkError('offline'));
    changed.close();
  }

  @override
  Future<Json> call(String method, [Json params = const {}]) async {
    methods.add(method);
    switch (method) {
      case Wire.syncSnapshot:
      case Wire.eventsSubscribe:
        return {
          'name': 'robin',
          'self': self,
          'human': true,
          'writable': writable,
          'rooms': ['team'],
          'peers': [
            {'address': peer, 'path': 'relay', 'connected': true},
          ],
        };
      case Wire.messageList:
        if (params['peer'] != 'west/bot') {
          return {'events': [], 'nextBefore': null};
        }
        if (params['before'] != null) {
          return {
            'events': [
              {...question, 'eventId': 'old'},
            ],
            'nextBefore': null,
          };
        }
        return {
          'events': [
            {...question, 'text': '追问 $revision'},
          ],
          'nextBefore': 2,
        };
      case Wire.messageSend:
      case Wire.taskCreate:
        writes.add(params);
        if (dropReceipt) throw const LinkError('lost', retry: true);
        return {'eventId': 'r1'};
      case Wire.caseGet:
        return {
          'events': [if (params['cursor'] == 0) question],
          'nextCursor': 1,
        };
    }
    throw StateError(method);
  }
}

NodeSession createSession(FakeNode fake) {
  final s = NodeSession(
    Device(Endpoint(ticket()), 'cert', 'key', 'route', pending: false),
    connect: (_) async => fake,
  );
  addTearDown(s.dispose);
  return s;
}

void main() {
  test('invitation checks expiry, credentials, transport and profile', () {
    expect(
      Invitation.parse(jsonEncode(ticket())).endpoint.address,
      'east/robin',
    );
    for (final change in [
      {'hub': 'ws://relay.example/link'},
      {'hub': 'wss://name@relay.example/link'},
      {'code': 'bad'},
      {'expires': 1},
      {'protocol': 'wrong'},
      {'writable': 'true'},
      {'node': '../other'},
    ]) {
      expect(
        () => Invitation.parse(jsonEncode({...ticket(), ...change})),
        throwsA(isA<LinkError>()),
      );
    }
  });

  test(
    'personal devices isolate credentials and never store the one-time secrets',
    () async {
      FlutterSecureStorage.setMockInitialValues({});
      final workspace = Workspace();
      final invite = Invitation.parse(jsonEncode(ticket()));
      final a = generateDevice(invite.endpoint);
      final b = generateDevice(invite.endpoint);
      expect(a.pin, isNot(b.pin));
      expect(a.serialize(), isNot(contains(invite.ticket)));
      expect(a.serialize(), isNot(contains(invite.code)));
      await workspace.remember(a);
      await workspace.remember(b);
      final restored = Workspace();
      await restored.load();
      expect(restored.sessions.length, 2);
      await restored.forget(restored.sessions.first);
      expect((await restored.storage.readAll()).length, 1);
      restored.dispose();
      workspace.dispose();
    },
  );

  test(
    'notifications refresh receipts, keep paged messages and honor write revocation',
    () async {
      final fake = FakeNode();
      final session = createSession(fake);
      await session.start();
      expect(fake.methods.first, Wire.eventsSubscribe);
      await session.older(peer);
      expect(session.history[peer]!.events.length, 2);
      fake.writable = false;
      fake.revision++;
      fake.changed.add(null);
      await Future<void>.delayed(Duration.zero);
      expect(session.history[peer]!.events.last['text'], '追问 2');
      expect(session.history[peer]!.events.first['eventId'], 'old');
      expect(session.canSend, isFalse);
      await expectLater(session.send(peer, 'no'), throwsA(isA<LinkError>()));
      expect(fake.writes, isEmpty);
    },
  );

  test(
    'client request ID survives an ambiguous send, replies preserve context',
    () async {
      final fake = FakeNode()..dropReceipt = true;
      final session = createSession(fake);
      await session.start();
      await expectLater(
        session.send(peer, 'B42', reply: question),
        throwsA(isA<LinkError>()),
      );
      fake.dropReceipt = false;
      await session.retry(peer);
      expect(fake.writes.first, fake.writes.last);
      expect(fake.writes.last, containsPair('caseId', 'case1'));
      expect(fake.writes.last, containsPair('threadId', 'th1'));
      expect(fake.writes.last, containsPair('replyTo', 'q1'));
      expect(fake.writes.last.containsKey('sender'), isFalse);
      await expectLater(
        session.send('#team', 'go', capability: 'build'),
        throwsA(isA<LinkError>()),
      );
      await session.send(peer, 'go', capability: 'build');
      expect(fake.methods, contains(Wire.taskCreate));
    },
  );

  test('wrong identity closes before reading any message', () async {
    final fake = FakeNode()..self = 'east/other';
    final session = createSession(fake);
    await session.start();
    expect(session.online, isFalse);
    expect(fake.done.isCompleted, isTrue);
    expect(session.history, isEmpty);
  });

  testWidgets('first launch and binding preview do not open the network', (
    tester,
  ) async {
    FlutterSecureStorage.setMockInitialValues({});
    tester.view.physicalSize = const Size(360, 740);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(const LinkApp());
    await tester.pumpAndSettle();
    await tester.tap(find.text('绑定第一个节点'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), jsonEncode(ticket()));
    await tester.ensureVisible(find.text('查看绑定信息'));
    await tester.tap(find.text('查看绑定信息'));
    await tester.pumpAndSettle();
    expect(find.text('east/robin'), findsOneWidget);
    expect(find.text('指纹一致，申请绑定'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('conversation uses same identity for an answer and a task', (
    tester,
  ) async {
    final fake = FakeNode();
    final session = createSession(fake);
    await session.start();
    await tester.pumpWidget(
      MaterialApp(
        theme: linkTheme(),
        home: Conversation(session: session, peer: peer),
      ),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.text('协作记录'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('回复'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), 'B42');
    await tester.tap(find.byTooltip('发送'));
    await tester.pumpAndSettle();
    expect(fake.writes.single['replyTo'], 'q1');
    await tester.tap(find.byTooltip('发起任务'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField).first, 'build');
    await tester.enterText(find.byType(TextField).last, 'compile');
    await tester.tap(find.byTooltip('提交任务'));
    await tester.pumpAndSettle();
    expect(fake.writes.last['capability'], 'build');
    expect(tester.takeException(), isNull);
  });
}
