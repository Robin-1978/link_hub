import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:link_app/agents.dart';
import 'package:link_app/development.dart';
import 'package:link_app/identity.dart';
import 'package:link_app/wire.dart';
import 'package:link_app/work_controller.dart';

import 'app_test.dart' show FakeNode, createSession;

class SyncNode extends FakeNode {
  SyncNode() {
    admin = {
      'identities': <Json>[],
      'development': <Json>[
        {'id': 'a', 'provider': 'codex', 'agent': 'codex', 'title': 'A'},
        {'id': 'b', 'provider': 'opencode', 'agent': 'opencode', 'title': 'B'},
      ],
    };
  }

  String? fail;
  final workReads = <String>[];
  Completer<void>? gate;

  @override
  Future<Json> call(String method, [Json params = const {}]) async {
    if (method == fail) throw const LinkError('请求超时，请核对最新状态', retry: true);
    if (method == Wire.developmentRead) {
      workReads.add(params['share']);
      final result = await super.call(method, params);
      await gate?.future;
      return result;
    }
    return super.call(method, params);
  }
}

void main() {
  for (final method in [Wire.syncSnapshot, Wire.messageList]) {
    testWidgets(
      'a failed $method retains the authenticated channel and recovers',
      (t) async {
        final fake = SyncNode();
        final node = createSession(fake, admin: true);
        await node.start();
        final before = node.synced;
        final history = node.history['west/bot'];
        expect(history, isNotNull);
        fake.fail = method;
        await node.refresh();
        expect(node.syncDelayed, isTrue);
        expect(node.online, isTrue);
        expect(node.synced, before);
        expect(node.history['west/bot'], same(history));
        expect(fake.done.isCompleted, isFalse);
        await t.pumpWidget(
          MaterialApp(
            home: Builder(
              builder: (context) => Text(nodeConnectionLabel(context, node)),
            ),
          ),
        );
        expect(find.textContaining('同步延迟'), findsOneWidget);
        fake.fail = null;
        await t.pump(const Duration(seconds: 16));
        expect(node.syncDelayed, isFalse);
        expect(node.online, isTrue);
        expect(
          fake.methods.where((m) => m == Wire.eventsSubscribe),
          hasLength(1),
        );
      },
    );
  }

  test(
    'a changed device identity still disconnects and stops retries',
    () async {
      final fake = SyncNode();
      final node = createSession(fake, admin: true);
      await node.start();
      fake.self = 'wrong/owner';
      await node.refresh();
      expect(
        node.online || node.canSend || node.syncDelayed || node.reconnecting,
        isFalse,
      );
      expect(fake.done.isCompleted, isTrue);
    },
  );

  testWidgets('a real disconnect cancels pending sync recovery', (t) async {
    final fake = SyncNode();
    final node = createSession(fake, admin: true);
    await node.start();
    fake.fail = Wire.messageList;
    await node.refresh();
    fake.close();
    await t.pump();
    expect(node.online || node.syncDelayed, isFalse);
    await t.pump(const Duration(seconds: 31));
    expect(fake.methods.where((m) => m == Wire.eventsSubscribe), hasLength(1));
  });

  testWidgets(
    'only the signaled session reads, once more after a burst during a read',
    (t) async {
      final fake = SyncNode();
      final node = createSession(fake, admin: true);
      await node.start();
      final a = WorkController(node, 'a', 'codex');
      final b = WorkController(node, 'b', 'opencode');
      await a.start();
      await b.start();
      fake.workReads.clear();
      fake.gate = Completer<void>();
      fake.changed.add({
        'projects': ['a'],
      });
      await t.pump();
      expect(fake.workReads, ['a']);
      fake.developmentMessages = [
        {'role': 'user', 'text': 'later input'},
      ];
      for (var i = 0; i < 4; i++) {
        fake.changed.add({
          'projects': ['a'],
        });
      }
      await t.pump();
      expect(fake.workReads, ['a']);
      fake.gate!.complete();
      await t.pump();
      expect(fake.workReads, ['a', 'a']);
      expect(a.entries.single['text'], 'later input');
      fake.changed.add({'projects': [], 'changes': <String, dynamic>{}});
      await t.pump();
      expect(fake.workReads, ['a', 'a']);
      fake.changed.add({});
      await t.pump();
      expect(fake.workReads, ['a', 'a', 'a', 'b']);
      a.dispose();
      b.dispose();
    },
  );

  testWidgets(
    'a slow read does not hold the stop button or block its receipt',
    (t) async {
      final fake = SyncNode();
      final node = createSession(fake, admin: true);
      await node.start();
      final work = WorkController(node, 'a', 'codex');
      await work.start();
      fake.gate = Completer<void>();
      final read = work.refresh();
      await t.pump();
      final result = await work.interrupt();
      expect(result, WorkReceipt.stopped);
      expect(work.interrupting, isFalse);
      expect(fake.writes.single['startQueued'], isFalse);
      fake.gate!.complete();
      await read;
      await t.pump();
      work.dispose();
    },
  );

  for (final queued in [false, true]) {
    testWidgets(
      'a change during confirmation cannot switch the requested action ($queued)',
      (t) async {
        final fake = SyncNode();
        final node = createSession(fake, admin: true);
        await node.start();
        const pending = <Json>[
          {'text': 'Q'},
        ];
        fake.developmentQueue = queued ? pending : [];
        fake.developmentSteerPending = 1;
        await t.pumpWidget(
          MaterialApp(home: DevelopmentPage(node, node.projects.first)),
        );
        await t.pumpAndSettle();
        await t.tap(find.byTooltip(queued ? '跳过当前，立即执行队列' : '停止当前运行'));
        await t.pumpAndSettle();
        expect(find.textContaining('Link 不会重发'), findsOneWidget);
        fake.developmentQueue = queued ? [] : pending;
        fake.changed.add(<String, dynamic>{});
        await t.pumpAndSettle();
        await t.tap(find.text(queued ? '跳过并执行队列' : '停止当前').last);
        await t.pumpAndSettle();
        if (queued) {
          expect(fake.writes, isEmpty);
          expect(find.text('普通队列已空，未中断当前运行'), findsOneWidget);
        } else {
          expect(fake.writes.single['startQueued'], isFalse);
        }
        await t.pumpWidget(const SizedBox());
      },
    );
  }
}
