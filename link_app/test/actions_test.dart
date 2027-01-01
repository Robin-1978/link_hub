import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:link_app/appearance.dart';
import 'package:link_app/home.dart';
import 'package:link_app/binding_page.dart';
import 'package:link_app/localization.dart';
import 'package:link_app/workspace.dart';
import 'package:link_app/identity.dart';
import 'package:link_app/agents.dart';
import 'package:link_app/project_picker.dart';
import 'package:link_app/conversation.dart';
import 'package:link_app/ui.dart';
import 'package:link_app/development.dart';
import 'package:link_app/link_inbox.dart';
import 'package:link_app/session.dart';
import 'package:link_app/wire.dart';
import 'package:link_app/work_controller.dart';
import 'package:link_app/timeline.dart';
import 'app_test.dart' show FakeNode, createSession, question, peer, ticket;

class EmptyCatalog extends FakeNode {
  @override
  Future<Json> call(String method, [Json params = const {}]) async {
    if (method == Wire.developmentList) {
      return {'items': <Json>[], 'more': false};
    }
    return super.call(method, params);
  }
}

class ParallelNode extends FakeNode {
  final requests = <Json>[];
  @override
  Future<Json> call(String method, [Json params = const {}]) async {
    if (method == Wire.developmentRead) requests.add(params);
    return super.call(method, params);
  }
}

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
  testWidgets(
    'Empty project list names the computer and follows workspace setup',
    (t) async {
      final source = <String, dynamic>{
        'id': 'src',
        'agent': 'first',
        'provider': 'pi',
      };
      final fake = EmptyCatalog()
        ..admin = {
          'identities': <Json>[],
          'developmentSources': [source],
        };
      final node = createSession(fake, admin: true);
      await node.start();
      await t.pumpWidget(
        MaterialApp(theme: linkTheme(), home: ProjectPicker(node, source)),
      );
      await t.pumpAndSettle();
      expect(find.textContaining('在 east'), findsOneWidget);
      expect(find.textContaining('设置工作区'), findsOneWidget);
      expect(find.text('打开其他目录'), findsNothing);
      fake.admin!['developmentSources'] = <Json>[
        {...source, 'workspace': true},
      ];
      await node.refresh();
      await t.pumpAndSettle();
      expect(find.text('打开其他目录'), findsOneWidget);
      expect(find.textContaining('设置工作区'), findsNothing);
      await t.pumpWidget(const SizedBox());
    },
  );
  testWidgets('Agent work stays off the desk even when there are 16 requests', (
    t,
  ) async {
    final fake = FakeNode();
    final agent = <String, dynamic>{
      'name': 'codex',
      'self': 'east/codex',
      'human': false,
      'state': 'running',
    };
    fake.admin = {
      'identities': [agent],
      'developmentSources': <Json>[
        {'agent': 'codex', 'id': 'src', 'provider': 'codex'},
      ],
      'development': <Json>[
        {
          'agent': 'codex',
          'id': 's0',
          'title': 'Personal session',
          'state': 'idle',
        },
      ],
    };
    final node = createSession(fake, admin: true);
    await node.start();
    for (final state in [
      'completed',
      'rejected',
      'blocked',
      'input_required',
      'running',
    ]) {
      agent['workSummary'] = <String, dynamic>{
        'total': 16,
        'item': {
          'caseId': 'a',
          'peer': peer,
          'state': state,
          'incoming': false,
          'updatedAt': 12,
        },
      };
      await t.pumpWidget(
        MaterialApp(
          theme: linkTheme(),
          home: Scaffold(body: ListView(children: agentCards(node))),
        ),
      );
      expect(find.text('Personal session'), findsOneWidget);
      expect(find.byTooltip('继续最近会话'), findsOneWidget);
      expect(find.textContaining('协作 ·'), findsNothing);
      expect(find.text('+15'), findsNothing);
      expect(find.text('需要处理'), findsNothing);
      expect(find.text('进行中'), findsNothing);
      expect(agentPriority(node, agent), 0);
    }
    expect(fake.methods, isNot(contains(Wire.workList)));
    expect(fake.methods, isNot(contains(Wire.caseGet)));
    await t.pumpWidget(const SizedBox());
  });

  for (final count in [1, 2]) {
    testWidgets(
      'Recent idle session and $count other active sessions open their own IDs',
      (t) async {
        final fake = ParallelNode()
          ..admin = {
            'identities': <Json>[
              {
                'name': 'codex',
                'self': 'east/codex',
                'human': false,
                'state': 'idle',
              },
            ],
            'developmentSources': <Json>[
              {'agent': 'codex', 'id': 'src', 'provider': 'codex'},
            ],
            'development': <Json>[
              for (int i = 0; i <= count; i++)
                {
                  'agent': 'codex',
                  'provider': 'codex',
                  'id': 's$i',
                  'title': 'Session $i',
                  'state': i == 0 ? 'idle' : 'running',
                },
            ],
          };
        final node = createSession(fake, admin: true);
        await node.start();
        await t.pumpWidget(
          MaterialApp(
            theme: linkTheme(),
            home: Scaffold(body: ListView(children: agentCards(node))),
          ),
        );
        expect(find.text('Session 0'), findsOneWidget);
        expect(find.text('进行中'), findsNothing);
        await t.tap(find.text('另有 $count 个运行中'));
        await t.pumpAndSettle();
        if (count > 1) {
          await t.tap(find.text('Session 2'));
          await t.pumpAndSettle();
        }
        expect(fake.requests.last['share'], 's$count');
        await t.pageBack();
        await t.pumpAndSettle();
        await t.tap(find.byTooltip('继续最近会话'));
        await t.pumpAndSettle();
        expect(fake.requests.last['share'], 's0');
        await t.pumpWidget(const SizedBox());
      },
    );
  }

  for (final policy in ['required', 'optional', 'none', 'alreadyAnswered']) {
    testWidgets('Direct inbox focus links only the first answer for $policy', (
      t,
    ) async {
      final fake = FakeNode()..threads = true;
      final node = createSession(fake);
      await node.start();
      final event = <String, dynamic>{
        ...question,
        'eventId': 'direct',
        'kind': 'message',
        'caseId': null,
        if (policy == 'alreadyAnswered') 'replyTo': 'another',
        if (policy == 'none' || policy == 'optional') 'responsePolicy': policy,
        'work': <String, dynamic>{
          'id': 'direct',
          'type': 'message',
          'state': 'received',
          'threadId': 'th1',
        },
      };
      await t.pumpWidget(
        MaterialApp(
          theme: linkTheme(),
          home: Conversation(session: node, peer: peer, focus: event),
        ),
      );
      await t.pumpAndSettle();
      for (final text in ['yes', 'one more']) {
        await t.enterText(find.byType(TextField), text);
        await t.tap(find.widgetWithText(FilledButton, '发送'));
        await t.pumpAndSettle();
        final answer =
            text == 'yes' && (policy == 'required' || policy == 'optional');
        expect(fake.writes.last['replyTo'], answer ? 'direct' : null);
        expect(fake.writes.last['threadId'], 'th1');
      }
      await t.pumpWidget(const SizedBox());
    });
  }

  testWidgets('Physical Nodes sort by work, not by reconnect or sync time', (
    t,
  ) async {
    FlutterSecureStorage.setMockInitialValues({});
    t.view.physicalSize = const Size(320, 740);
    t.view.devicePixelRatio = 1;
    addTearDown(t.view.reset);
    await t.pumpWidget(
      MaterialApp(
        theme: linkTheme(),
        home: Home(
          appearance: AppearanceController(),
          language: LanguageController(),
        ),
      ),
    );
    await t.pumpAndSettle();
    final dynamic home = t.state(find.byType(Home));
    final Workspace workspace = home.workspace;
    NodeSession machine(String name, int updated, {bool online = true}) {
      final session = NodeSession(
        Device(
          Endpoint({...ticket(), 'node': name, 'admin': true}),
          'cert',
          'key',
          'route',
          pending: false,
        ),
        connect: (_) async => FakeNode(),
      );
      session.online = online;
      session.writable = true;
      session.admin = {
        'identities': <Json>[
          {
            'name': 'codex',
            'self': '$name/codex',
            'human': false,
            'runner': 'acp',
            'state': 'idle',
            'provider': 'codex',
          },
        ],
        'developmentSources': <Json>[
          {'agent': 'codex', 'id': 'src', 'provider': 'codex'},
        ],
        'development': <Json>[
          {
            'agent': 'codex',
            'provider': 'codex',
            'id': 'id',
            'project': name,
            'title': '同名会话非常长的标题以确保屏幕狭窄时仍能看到项目名',
            'updatedAt': updated,
          },
        ],
      };
      return session;
    }

    final old = machine('alpha', 1), recent = machine('beta', 3);
    final offline = machine('gamma', 4, online: false);
    workspace.sessions.addAll([offline, old, recent]);
    Future<void> expectFirst(String name) async {
      t.element(find.byType(Home)).markNeedsBuild();
      await t.pumpAndSettle();
      expect(t.takeException(), isNull);
      expect(
        t.widget<NodeSection>(find.byType(NodeSection).first).group.label,
        name,
      );
    }

    await expectFirst('beta');
    expect(find.textContaining('beta / 同名会话'), findsOneWidget);
    expect(find.text('已全部处理'), findsNothing);
    old.identities.single['workSummary'] = {
      'total': 16,
      'item': {'state': 'blocked', 'updatedAt': 1000},
    };
    old.identities.single['state'] = 'running';
    old.synced = DateTime.now();
    await expectFirst('beta');
    old.projects.first['state'] = 'running';
    await expectFirst('alpha');
    expect(find.text('进行中'), findsOneWidget);
    await workspace.togglePinned(offline.nodeKey);
    await expectFirst('gamma');
    await t.pumpWidget(const SizedBox());
  });

  testWidgets(
    'Personal alerts keep answers actionable and peer traffic stays silent',
    (t) async {
      FlutterSecureStorage.setMockInitialValues({});
      final fake = FakeNode()..threads = true;
      final alerts = <Json>[];
      final node = NodeSession(
        Device(
          Endpoint(ticket()),
          '-----BEGIN CERTIFICATE-----\nAQID\n-----END CERTIFICATE-----',
          'key',
          'route',
          pending: false,
        ),
        connect: (_) async => fake,
        onAlert: (_, alert) => alerts.add(alert),
      );
      await node.start();
      fake.changed.add({
        'alerts': <Json>[
          for (final kind in ['result', 'question', 'blocked'])
            {'kind': kind, 'agent': 'codex', 'peer': peer, 'caseId': 'private'},
          {
            'kind': 'question',
            'agent': 'robin',
            'peer': peer,
            'caseId': 'case1',
          },
          {'kind': 'result', 'agent': 'robin', 'peer': peer, 'caseId': 'case1'},
          {'kind': 'permission', 'share': 'native'},
          {'kind': 'finished', 'share': 'native'},
          {'kind': 'approval'},
        ],
      });
      await t.pump();
      expect(alerts.map((a) => a['kind']), [
        'question',
        'result',
        'permission',
        'finished',
        'approval',
      ]);
      await t.pumpWidget(
        MaterialApp(
          theme: linkTheme(),
          home: Home(
            appearance: AppearanceController(),
            language: LanguageController(),
          ),
        ),
      );
      await t.pumpAndSettle();
      final dynamic home = t.state(find.byType(Home));
      final Workspace workspace = home.workspace;
      workspace.sessions.add(node);
      const channel = MethodChannel('dev.linkhub.link_app/alerts');
      final messenger =
          TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
      var target = 'older-case';
      messenger.setMockMethodCallHandler(
        channel,
        (call) async => call.method == 'take'
            ? jsonEncode({
                'device': node.device.id,
                'agent': 'robin',
                'peer': peer,
                'caseId': target,
              })
            : true,
      );
      addTearDown(() => messenger.setMockMethodCallHandler(channel, null));
      home.didChangeAppLifecycleState(AppLifecycleState.resumed);
      await t.pumpAndSettle();
      expect(find.byType(LinkInboxPage), findsOneWidget);
      expect(find.byType(Conversation), findsNothing);
      await t.pageBack();
      await t.pumpAndSettle();
      target = 'case1';
      home.didChangeAppLifecycleState(AppLifecycleState.resumed);
      await t.pumpAndSettle();
      expect(find.byType(Conversation), findsOneWidget);
      expect(find.byType(CasePage), findsNothing);
      await t.enterText(find.byType(TextField), 'build-42');
      await t.tap(find.widgetWithText(FilledButton, '发送'));
      await t.pumpAndSettle();
      expect(fake.writes.single['replyTo'], 'q1');
      expect(fake.writes.single['threadId'], 'th1');
      expect(node.address, 'east/robin');
      await t.pumpWidget(const SizedBox());
    },
  );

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
    expect(work.queue, hasLength(2));
    fake.developmentMessages = [
      old,
      {...old, 'entryId': 'native2', 'clientRequestId': 'B'},
    ];
    await work.refresh();
    expect(work.entries, hasLength(2));
    expect(work.queue.single['clientRequestId'], 'C');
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
  testWidgets(
    'setup instructions contain only a public guide and never open the network',
    (t) async {
      String? copied;
      final messenger =
          TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
      messenger.setMockMethodCallHandler(SystemChannels.platform, (call) async {
        if (call.method == 'Clipboard.setData') copied = call.arguments['text'];
        return null;
      });
      addTearDown(
        () => messenger.setMockMethodCallHandler(SystemChannels.platform, null),
      );
      await t.pumpWidget(MaterialApp(home: Scaffold(body: SetupHelp())));
      await t.tap(find.text('电脑还没安装？'));
      await t.pumpAndSettle();
      await t.tap(find.text('复制安装说明'));
      await t.pumpAndSettle();
      expect(copied, contains('docs/agent-setup.md'));
      expect(copied, contains('doctor'));
      expect(copied, isNot(contains('wss://')));
      expect(copied, isNot(contains('lh1.')));
    },
  );

  testWidgets('full screen result stays fixed while a new turn finishes', (
    t,
  ) async {
    final project = <String, dynamic>{
      'id': 's',
      'provider': 'codex',
      'agent': 'codex',
      'title': 'result',
    };
    final fake = FakeNode()
      ..admin = {
        'identities': <Json>[],
        'development': [project],
      }
      ..developmentMessages = [
        {
          'role': 'assistant',
          'text': 'first report',
          'entryId': '1',
          'phase': 'final_answer',
        },
      ];
    final node = createSession(fake, admin: true);
    await node.start();
    await t.pumpWidget(
      MaterialApp(
        theme: linkTheme(brightness: Brightness.dark),
        home: DevelopmentPage(node, project),
      ),
    );
    await t.pumpAndSettle();
    expect(find.byIcon(Icons.menu_book_rounded), findsOneWidget);
    expect(find.byIcon(Icons.open_in_full_rounded), findsNothing);
    await t.tap(find.byTooltip('全屏阅读'));
    await t.pumpAndSettle();
    fake.developmentMessages = [
      {
        'role': 'assistant',
        'text': 'next report',
        'entryId': '2',
        'phase': 'final_answer',
      },
    ];
    fake.changed.add({});
    await t.pumpAndSettle();
    expect(find.textContaining('first report'), findsOneWidget);
    expect(find.textContaining('next report'), findsNothing);
    expect(find.byTooltip('复制结果'), findsOneWidget);
    await t.pageBack();
    await t.pumpAndSettle();
    await t.tap(find.byTooltip('会话设置'));
    await t.pumpAndSettle();
    await t.tap(find.text('阅读最近结果'));
    await t.pumpAndSettle();
    expect(find.textContaining('next report'), findsOneWidget);
    expect(fake.writes, isEmpty);
    await t.pumpWidget(const SizedBox());
  });
}
