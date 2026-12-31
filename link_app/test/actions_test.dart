import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:link_app/identity.dart';
import 'package:link_app/agents.dart';
import 'package:link_app/conversation.dart';
import 'package:link_app/ui.dart';
import 'package:link_app/development.dart';
import 'package:link_app/link_inbox.dart';
import 'package:link_app/session.dart';
import 'package:link_app/wire.dart';
import 'package:link_app/work_controller.dart';
import 'package:link_app/timeline.dart';
import 'app_test.dart' show FakeNode, createSession, question, peer;

class TaskNode extends FakeNode {
  @override
  Future<Json> call(String method, [Json params = const {}]) async {
    if (method == Wire.messageList && params['peer'] == peer) {
      return {
        'events': <Json>[
          {
            ...question,
            'eventId': 'event-19',
            'caseId': 'case-5',
            'kind': 'request_task',
            'text': '校验附件并提交结果',
            'work': <String, dynamic>{
              'id': 'event-19',
              'threadId': 'th1',
              'taskId': 'event-19',
              'type': 'task',
              'state': 'queued',
            },
            'task': <String, dynamic>{
              'taskId': 'event-19',
              'version': 4,
              'status': 'ready',
            },
          },
        ],
        'nextBefore': null,
      };
    }
    return super.call(method, params);
  }
}

void main() {
  testWidgets('Non-resumable ACP asks before starting a new context', (
    t,
  ) async {
    final project = <String, dynamic>{
      'id': 's',
      'title': 'one',
      'provider': 'pi',
      'agent': 'pi',
      'historyOnly': true,
    };
    final fake = FakeNode()
      ..admin = {
        'identities': <Json>[],
        'development': [project],
      };
    final node = createSession(fake, admin: true);
    await node.start();
    await t.pumpWidget(
      MaterialApp(theme: linkTheme(), home: DevelopmentPage(node, project)),
    );
    await t.pumpAndSettle();
    await t.enterText(find.byType(TextField), 'continue');
    await t.pump();
    await t.tap(find.byTooltip('插入当前'));
    await t.pumpAndSettle();
    expect(find.text('用新上下文发送？'), findsOneWidget);
    await t.tap(find.text('返回').last);
    await t.pumpAndSettle();
    expect(fake.writes, isEmpty);
    expect(find.text('continue'), findsOneWidget);
    await t.pumpWidget(const SizedBox());
  });
  testWidgets('Files filter finds older attachments across topics', (t) async {
    final node = createSession(
      FakeNode()..admin = {'identities': <Json>[]},
      admin: true,
    );
    await node.start();
    node.history[peer] = History([
      for (int i = 0; i < 17; i++)
        {
          ...question,
          'text': 'record-$i',
          'eventId': 'e$i',
          'createdAt': i,
          'work': <String, dynamic>{
            'type': 'message',
            'state': 'received',
            'threadId': 't$i',
          },
          if (i == 0)
            'attachments': [
              {'name': 'earliest.png'},
            ],
        },
    ], null);
    await t.pumpWidget(
      MaterialApp(theme: linkTheme(), home: LinkInboxPage([node])),
    );
    await t.pumpAndSettle();
    await t.tap(find.text('附件'));
    await t.pumpAndSettle();
    expect(find.text('earliest.png'), findsOneWidget);
    expect(find.text('record-16'), findsNothing);
    await t.tap(find.text('全部记录'));
    await t.pumpAndSettle();
    expect(find.text('record-16'), findsOneWidget);
    await t.pumpWidget(const SizedBox());
  });
  for (final action in ['取消任务', '提交结果']) {
    testWidgets('Receiver sends correct version for $action', (t) async {
      final fake = TaskNode()
        ..admin = {'identities': <Json>[]}
        ..threads = true;
      final node = createSession(fake, admin: true);
      await node.start();
      await t.pumpWidget(
        MaterialApp(
          theme: linkTheme(),
          home: Conversation(session: node, peer: peer, initialThread: 'th1'),
        ),
      );
      await t.pumpAndSettle();
      await t.tap(find.text(action).first);
      await t.pumpAndSettle();
      if (action == '提交结果') {
        await t.enterText(find.byType(TextField).last, 'checked');
        await t.pumpAndSettle();
      }
      await t.tap(find.text('确定'));
      await t.pumpAndSettle();
      expect(fake.writes.single, {
        'operation': 'task',
        'data': {
          'name': 'robin',
          'taskId': 'event-19',
          'version': 4,
          'action': action == '提交结果' ? 'complete' : 'cancel',
          if (action == '提交结果') 'text': 'checked',
        },
      });
      await t.pumpWidget(const SizedBox());
    });
  }
  testWidgets('MCP-only identity explains local setup', (t) async {
    final fake = FakeNode()
      ..admin = {
        'identities': <Json>[
          {
            'name': 'codex',
            'self': 'east/codex',
            'human': false,
            'peers': <Json>[],
            'rooms': <String>[],
          },
        ],
        'developmentSources': <Json>[],
      };
    final node = createSession(fake, admin: true);
    await node.start();
    await t.pumpWidget(
      MaterialApp(
        theme: linkTheme(),
        home: Scaffold(body: ListView(children: agentCards(node))),
      ),
    );
    await t.tap(find.text('待接入客户端'));
    await t.pumpAndSettle();
    expect(find.textContaining('点击「接入客户端」'), findsOneWidget);
    expect(fake.writes, isEmpty);
    await t.pumpWidget(const SizedBox());
  });
  testWidgets('The same words in different requests keep distinct IDs', (
    t,
  ) async {
    final old = <String, dynamic>{
      'role': 'user',
      'entryId': 'native1',
      'clientRequestId': 'A',
      'text': '继续',
    };
    final queue = <Json>[
      for (final id in ['B', 'C'])
        {
          'origin': 'native',
          'delivery': 'queued',
          'clientRequestId': id,
          'text': '继续',
        },
    ];
    final first = TimelineMerge.markLocal([old], queue, []);
    expect(first.first['clientRequestId'], 'A');
    final fake = FakeNode()
      ..developmentMessages = [old]
      ..developmentQueue = queue
      ..admin = {
        'identities': <Json>[],
        'development': <Json>[
          {'id': 's', 'title': 'sync', 'provider': 'codex'},
        ],
      };
    final node = createSession(fake, admin: true);
    await node.start();
    final work = WorkController(node, 's', 'codex');
    await work.start();
    expect(work.queued, 2);
    expect(work.waitingEntries(), hasLength(2));
    fake.developmentMessages = [
      old,
      {...old, 'entryId': 'native2', 'clientRequestId': 'B'},
    ];
    await work.refresh();
    expect(work.entries, hasLength(2));
    expect(work.waitingEntries().single['clientRequestId'], 'C');
    work.dispose();
  });
  test('idless echoes only match fresh user input once', () {
    final old = <String, dynamic>{'role': 'user', 'text': '继续'};
    final now = <String, dynamic>{'clientRequestId': 'new', 'text': '继续'};
    final rows = TimelineMerge.markLocal(
      [
        old,
        {'role': 'assistant', 'text': '继续'},
        old,
      ],
      [now],
      [old],
    );
    expect(rows.map(TimelineMerge.requestId), [null, null, 'new']);
    expect(TimelineMerge.withoutConfirmedQueue([now], [old], previous: [old]), [
      now,
    ]);
  });
}
