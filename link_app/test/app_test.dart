import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:link_app/admin.dart';
import 'package:link_app/agents.dart';
import 'package:link_app/cache.dart';
import 'package:link_app/inbox.dart';
import 'package:link_app/channel.dart';
import 'package:link_app/chats.dart';
import 'package:link_app/conversation.dart';
import 'package:link_app/direct.dart';
import 'package:link_app/development.dart';
import 'package:link_app/identity.dart';
import 'package:link_app/main.dart';
import 'package:link_app/session.dart';
import 'package:link_app/ui.dart';
import 'package:link_app/threads.dart';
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
  'work': {
    'id': 'q1',
    'type': 'input_required',
    'state': 'waiting_input',
    'threadId': 'th1',
    'taskId': 'case1',
  },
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
  final changed = StreamController<Json>.broadcast();
  final done = Completer<LinkError>();
  final writes = <Json>[];
  final methods = <String>[];
  Completer<void>? pause;
  Json? admin;
  Json? prompt;
  bool threads = false;
  String? p2p;
  final reads = <Json>[];
  bool writable = true, dropReceipt = false;
  String developmentSendState = 'queued';
  bool omitNodeVersion = false;
  bool echoNativeMessageOnDevelopmentSend = false;
  Completer<void>? projectPause;
  String self = 'east/robin';
  int revision = 1;
  List<Json> developmentMessages = const [];
  List<Json> developmentQueue = const [];
  int developmentSteerPending = 0;
  String? developmentSteerPreview;
  List<String> controls = const ['model', 'effort', 'steer', 'interrupt'];
  String turnState = 'running';
  Json? casePage;
  @override
  Stream<Json> get changes => changed.stream;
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
      case Wire.developmentList:
        return {
          'items': <Json>[
            if (params['project'] == null)
              {
                'id': 'project',
                'title': 'robot',
                'updatedAt': 1700000000,
                'count': 1,
              }
            else
              {'id': 'thread', 'title': '修复导航', 'updatedAt': 1700000000},
          ],
          'more': false,
        };
      case Wire.developmentFolders:
        return {
          'title': 'ws',
          'parent': 'root',
          'items': <Json>[],
          'more': false,
        };
      case Wire.developmentOpen:
      case Wire.developmentCreate:
        writes.add(params);
        admin!['development'] = <Json>[
          {
            'agent': 'project-a',
            'provider': 'opencode',
            'id': 'active',
            'title': '当前开发',
          },
        ];
        return {'state': 'opened', 'share': 'active'};
      case Wire.developmentModels:
        return {
          'models': [
            {'id': 'small', 'title': 'Small'},
            {'id': 'large', 'title': 'Large'},
          ],
          'current': 'small',
          'efforts': ['low', 'high'],
        };
      case Wire.developmentRead:
        await projectPause?.future;
        return {
          'state': prompt == null ? turnState : 'waiting',
          'controls': controls,
          'messages': developmentMessages,
          'queued': developmentQueue.length,
          'queue': developmentQueue,
          'steerPending': developmentSteerPending,
          'steerPreview': ?developmentSteerPreview,
          'prompt': ?prompt,
        };
      case Wire.developmentSend:
      case Wire.developmentReply:
        writes.add(params);
        if (method == Wire.developmentReply) prompt = null;
        if (method == Wire.developmentSend &&
            developmentSendState == 'queued' &&
            !echoNativeMessageOnDevelopmentSend) {
          developmentQueue = [
            ...developmentQueue,
            {
              'text': params['text'],
              'clientRequestId': params['clientRequestId'],
              'delivery': 'queued',
              'origin': 'native',
            },
          ];
        }
        if (method == Wire.developmentSend &&
            echoNativeMessageOnDevelopmentSend) {
          developmentMessages = [
            {'role': 'user', 'text': params['text']},
          ];
        }
        return {
          'state': method == Wire.developmentSend
              ? developmentSendState
              : 'accepted',
        };
      case Wire.developmentInterrupt:
        writes.add(params);
        return {'state': 'interrupted', 'queued': 0};
      case Wire.syncSnapshot:
      case Wire.eventsSubscribe:
        return {
          'name': 'robin',
          'self': self,
          'human': true,
          'writable': writable,
          'threads': threads,
          if (!omitNodeVersion) 'nodeVersion': '0.22.1',
          'p2p': ?p2p,
          'admin': ?admin,
          'rooms': ['team'],
          'peers': [
            {
              'address': peer,
              'path': 'relay',
              'connected': true,
              'allowedIncomingTasks': <String>[],
            },
          ],
        };
      case 'NodeStatus':
        return {
          'nodeId': 'east',
          'version': '0.22.1',
          'healthy': true,
          'agents': <String, dynamic>{},
        };
      case Wire.threadList:
        return {
          'threads': [
            for (final id in ['th1', 'previous'])
              <String, dynamic>{
                'threadId': id,
                'title': id == 'th1' ? '当前主题' : '以前的讨论',
                'updatedAt': 1700000000,
                'count': 1,
              },
          ],
          'nextBefore': null,
        };
      case Wire.messageList:
        reads.add(params);
        if (params['threadId'] == 'previous') {
          return {
            'events': [
              {
                ...question,
                'threadId': 'previous',
                'eventId': 'other',
                'text': '之前的消息',
              },
            ],
            'nextBefore': null,
          };
        }
        if (params['threadId'] != null && params['threadId'] != 'th1') {
          return {'events': [], 'nextBefore': null};
        }
        if (params['peer'] != 'west/bot') {
          return {'events': [], 'nextBefore': null};
        }
        if (params['before'] != null) {
          await pause?.future;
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
      case Wire.adminAction:
        writes.add(params);
        await pause?.future;
        if (dropReceipt) throw const LinkError('lost', retry: true);
        return {'eventId': 'r1'};
      case Wire.caseGet:
        reads.add(params);
        if (casePage != null) return casePage!;
        await pause?.future;
        return {
          'events': [if (params['cursor'] == 0) question],
          'nextCursor': 1,
        };
    }
    throw StateError(method);
  }
}

NodeSession createSession(FakeNode fake, {bool admin = false}) {
  final s = NodeSession(
    Device(
      Endpoint({...ticket(), if (admin) 'admin': true}),
      'cert',
      'key',
      'route',
      pending: false,
    ),
    connect: (_) async => fake,
  );
  addTearDown(s.dispose);
  return s;
}

void main() {
  test(
    'a cold notification waits for the original authenticated connection',
    () async {
      final delayed = Completer<Channel>();
      final node = NodeSession(
        Device(Endpoint(ticket()), 'cert', 'key', 'route', pending: false),
        connect: (_) => delayed.future,
      );
      addTearDown(node.dispose);
      final first = node.start();
      var ready = false;
      final tap = node.refresh().then((_) => ready = node.online);
      await Future<void>.delayed(Duration.zero);
      expect(ready, isFalse);
      delayed.complete(FakeNode());
      await Future.wait([first, tap]);
      expect(ready, isTrue);
    },
  );

  testWidgets(
    'case progress groups peers and only labels evidence-backed results verified',
    (tester) async {
      final fake = FakeNode()
        ..casePage = {
          'steps': <Json>[
            {
              'eventId': 't1',
              'incoming': false,
              'peer': 'west/bot',
              'state': 'completed',
              'title': 'Build',
            },
            {
              'eventId': 't2',
              'incoming': false,
              'peer': 'other/agent',
              'state': 'completed',
              'verified': true,
              'title': 'Test',
            },
          ],
          'stepCount': 2,
          'events': <Json>[
            for (final task in ['t1', 't2'])
              {
                ...question,
                'eventId': 'result-$task',
                'replyTo': task,
                'kind': 'result',
                'text': task == 't1' ? 'Plain reply' : 'Test report',
                if (task == 't2') 'verification': '12 tests passed',
                'work': {
                  'id': 'result-$task',
                  'type': 'result',
                  'taskId': task,
                  'threadId': 'topic',
                  'state': 'completed',
                },
              },
          ],
          'nextCursor': 2,
        };
      final node = createSession(fake);
      await node.start();
      await tester.pumpWidget(
        MaterialApp(
          theme: linkTheme(),
          home: CasePage(node, 'case1', 'west/bot'),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('已返回结果'), findsWidgets);
      expect(find.text('执行方已验证'), findsWidgets);
      expect(find.text('已完成'), findsNothing);
      await tester.tap(find.text('Test'));
      await tester.pumpAndSettle();
      expect(find.text('12 tests passed'), findsOneWidget);
      expect(find.text('显示全部记录'), findsOneWidget);
      await tester.tap(find.text('显示全部记录'));
      await tester.pumpAndSettle();
      expect(find.text('显示全部记录'), findsNothing);
      await tester.pumpWidget(const SizedBox());
    },
  );

  test('Node snapshot exposes its release version', () async {
    final fake = FakeNode();
    final session = createSession(fake);
    await session.start();
    expect(session.nodeVersion, '0.22.1');
  });

  test('Node version falls back to the authenticated status query', () async {
    final fake = FakeNode()..omitNodeVersion = true;
    final session = createSession(fake);
    await session.start();
    expect(session.nodeVersion, '0.22.1');
    expect(fake.methods, contains('NodeStatus'));
  });

  test('owner contact labels stay at Node level', () {
    expect(peerLabel('june/owner'), 'june');
    expect(peerLabel('june/opencode'), 'june/opencode');
    expect(peerLabel('#team'), '#team');
  });

  test('same Node credentials are presented as one group', () {
    final owner = createSession(FakeNode(), admin: true);
    final legacyInvite = ticket()..['owner'] = 'opencode';
    final legacy = NodeSession(
      Device(
        Endpoint(legacyInvite),
        'cert-legacy',
        'key-legacy',
        'route-legacy',
        pending: false,
      ),
      connect: (_) async => FakeNode(),
    );
    addTearDown(legacy.dispose);

    final group = NodeGroup([legacy, owner]);
    expect(group.sessions, [owner, legacy]);
    expect(group.label, 'east');
    expect(group.hasLegacyIdentityBinding, isTrue);
    expect(group.bindingLabels, ['完整 Node 管理', 'opencode']);
  });

  for (final mode in ['resume', 'create', 'folder']) {
    testWidgets('project-a keeps OpenCode on the same card and can $mode', (
      tester,
    ) async {
      final fake = FakeNode()
        ..admin = {
          'identities': <Json>[
            {
              'name': 'project-a',
              'self': 'east/project-a',
              'human': false,
              'provider': 'opencode',
              'rooms': <String>[],
              'peers': <Json>[],
            },
          ],
          'developmentSources': <Json>[
            {
              'id': 'oc',
              'provider': 'opencode',
              'agent': 'project-a',
              'workspace': true,
            },
          ],
          'development': <Json>[
            {
              'id': 'old',
              'provider': 'opencode',
              'agent': 'project-a',
              'title': 'old',
            },
          ],
        };
      final node = createSession(fake, admin: true);
      await node.start();
      await tester.pumpWidget(
        MaterialApp(
          theme: linkTheme(),
          home: Scaffold(body: ListView(children: agentCards(node))),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.byType(Card), findsOneWidget);
      expect(find.text('project-a'), findsOneWidget);
      expect(find.byTooltip('Hub 中继'), findsOneWidget);
      expect(find.text('在线'), findsNothing);
      expect(fake.methods, isNot(contains(Wire.developmentList)));
      Future<void> tap(String name) async {
        await tester.tap(find.text(name));
        await tester.pumpAndSettle();
      }

      await tester.tap(find.text('project-a'));
      await tester.pumpAndSettle();
      if (mode == 'folder') {
        await tap('打开其他目录');
        await tap('新建文件夹和会话');
        await tester.enterText(
          find.widgetWithText(TextField, '新文件夹名称'),
          '../bad',
        );
        await tap('发送并开始');
        expect(fake.writes, isEmpty);
        await tester.enterText(
          find.widgetWithText(TextField, '新文件夹名称'),
          'robot',
        );
      } else {
        await tap('robot');
        await tap(mode == 'resume' ? '修复导航' : '新建会话');
      }
      if (mode != 'resume') {
        await tester.enterText(
          find.widgetWithText(TextField, '第一条指令'),
          'start',
        );
        await tap('发送并开始');
      }
      expect(find.text('当前开发'), findsOneWidget);
      expect(fake.writes.single, {
        'source': 'oc',
        'project': mode == 'folder' ? 'root' : 'project',
        if (mode == 'resume') 'session': 'thread',
        if (mode == 'folder') 'folder': 'robot',
        if (mode != 'resume') ...{
          'clientRequestId': isNotEmpty,
          'text': 'start',
        },
      });
      await tester.pumpWidget(const SizedBox());
    });
  }
  testWidgets('cross-project trust is directional and can be revoked', (
    tester,
  ) async {
    final route = <String, dynamic>{
      'id': 'once',
      'source': 'west/app',
      'target': 'east/ops',
      'approved': false,
      'sender': 'west/a',
      'recipient': 'east/b',
      'preview': 'Run tests',
    };
    final fake = FakeNode()
      ..admin = {
        'identities': <Json>[],
        'collaborations': [route],
      };
    final session = createSession(fake, admin: true);
    await session.start();
    for (final granted in [false, true]) {
      route['approved'] = granted;
      await session.refresh();
      expect(Inbox([session]).collaborations.length, granted ? 0 : 1);
      await tester.pumpWidget(
        MaterialApp(home: Scaffold(body: CollaborationCard(session, route))),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.text(granted ? '撤销' : '查看'));
      await tester.pumpAndSettle();
      expect(find.text('west/app → east/ops'), findsWidgets);
      if (!granted) expect(find.text('Run tests'), findsOneWidget);
      await tester.tap(find.text(granted ? '确认撤销' : '允许协作'));
      await tester.pumpAndSettle();
      expect(fake.writes.last, {
        'operation': 'collaboration',
        'data': {'id': 'once', 'action': granted ? 'revoke' : 'approve'},
      });
    }
  });

  for (final provider in ['codex', 'opencode']) {
    testWidgets('$provider prompt, queue and revoke', (tester) async {
      final permission = provider == 'codex';
      final project = <String, dynamic>{
        'provider': provider,
        'title': 'My project',
        'id': 's',
        'pending': 'p',
      };
      final fake = FakeNode()
        ..admin = {
          'identities': [
            for (final name in ['robin', provider])
              <String, dynamic>{
                'name': name,
                'self': 'east/$name',
                'human': name == 'robin',
                'peers': <Json>[],
                'rooms': <String>[],
              },
          ],
          'development': [project],
        }
        ..prompt = {
          'id': 'p',
          'kind': permission ? 'permission' : 'question',
          'detail': permission ? 'test --local' : '选择平台',
          'fields': <Json>[
            if (!permission)
              {
                'label': '目标平台',
                'multiple': false,
                'custom': false,
                'options': ['Linux', 'Android'],
              },
          ],
        };
      final session = createSession(fake, admin: true);
      await session.start();
      expect(Inbox([session]).requests, hasLength(1));
      await tester.pumpWidget(
        MaterialApp(
          theme: linkTheme(),
          home: DevelopmentPage(session, project),
        ),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.text('查看'));
      await tester.pumpAndSettle();
      if (!permission) await tester.tap(find.text('Android'));
      await tester.pumpAndSettle();
      await tester.tap(find.text(permission ? '仅允许一次' : '提交答案'));
      await tester.pumpAndSettle();
      expect(fake.writes.single, {
        'share': 's',
        'prompt': 'p',
        'decision': permission ? 'allowOnce' : 'answer',
        if (!permission)
          'answers': {
            '0': [1],
          },
      });
      project.remove('pending');
      await session.refresh();
      expect(Inbox([session]).requests, isEmpty);
      await tester.pumpAndSettle();
      await tester.enterText(find.byType(TextField), 'next');
      await tester.pump();
      await tester.tap(find.byTooltip('插入当前'));
      await tester.pumpAndSettle();
      expect(fake.writes.last['text'], 'next');
      expect(fake.writes.last.containsKey('asIdentity'), false);
      expect(find.textContaining('等待队列 · 1 条'), findsOneWidget);
      expect(find.textContaining('已排队'), findsNothing);
      fake.admin!.remove('development');
      await session.refresh();
      await tester.pumpAndSettle();
      expect(find.text('已停止分享'), findsOneWidget);
      expect(find.byType(TextField), findsNothing);
      await tester.pumpWidget(const SizedBox());
    });
  }

  testWidgets('development hard refresh restores a temporarily missing grant', (
    tester,
  ) async {
    final project = <String, dynamic>{
      'id': 'active',
      'agent': 'codex',
      'provider': 'codex',
      'title': '当前开发',
    };
    final fake = FakeNode()
      ..admin = {
        'identities': <Json>[
          {
            'name': 'codex',
            'self': 'east/codex',
            'human': false,
            'provider': 'codex',
            'peers': <Json>[],
            'rooms': <String>[],
          },
        ],
        'development': [project],
      };
    final session = createSession(fake, admin: true);
    await session.start();
    fake.admin!.remove('development');
    await session.refresh();
    await tester.pumpWidget(
      MaterialApp(theme: linkTheme(), home: DevelopmentPage(session, project)),
    );
    await tester.pumpAndSettle();
    expect(find.byTooltip('重新读取最新进度'), findsOneWidget);

    fake.admin!['development'] = [project];
    await tester.tap(find.byTooltip('重新读取最新进度'));
    await tester.pumpAndSettle();
    expect(fake.methods, contains(Wire.syncSnapshot));
    expect(fake.methods, contains(Wire.developmentRead));
    expect(find.text('进行中'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets(
    'development page reads native output on the first change signal',
    (tester) async {
      final project = <String, dynamic>{
        'id': 'active',
        'agent': 'codex',
        'provider': 'codex',
        'title': '当前开发',
      };
      final fake = FakeNode()
        ..admin = {
          'identities': <Json>[
            {
              'name': 'codex',
              'self': 'east/codex',
              'human': false,
              'provider': 'codex',
              'peers': <Json>[],
              'rooms': <String>[],
            },
          ],
          'development': [project],
        };
      final session = createSession(fake, admin: true);
      await session.start();
      await tester.pumpWidget(
        MaterialApp(
          theme: linkTheme(),
          home: DevelopmentPage(session, project),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('进行中'), findsOneWidget);

      fake.developmentMessages = [
        {'role': 'assistant', 'text': '新的 Codex 输出'},
      ];
      fake.changed.add(const {});
      await tester.pump(const Duration(milliseconds: 200));
      await tester.pumpAndSettle();
      expect(find.text('新的 Codex 输出'), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
    },
  );

  testWidgets('development page keeps output when a stale snapshot arrives', (
    tester,
  ) async {
    final project = <String, dynamic>{
      'id': 'active',
      'agent': 'codex',
      'provider': 'codex',
      'title': '当前开发',
    };
    final fake = FakeNode()
      ..admin = {
        'identities': <Json>[
          {
            'name': 'codex',
            'self': 'east/codex',
            'human': false,
            'provider': 'codex',
            'peers': <Json>[],
            'rooms': <String>[],
          },
        ],
        'development': [project],
      }
      ..developmentMessages = [
        {'role': 'assistant', 'text': '第一段输出，更多实时内容', 'phase': 'final_answer'},
        {'role': 'tool', 'text': '执行中'},
      ];
    final session = createSession(fake, admin: true);
    await session.start();
    await tester.pumpWidget(
      MaterialApp(theme: linkTheme(), home: DevelopmentPage(session, project)),
    );
    await tester.pumpAndSettle();
    expect(find.text('执行中'), findsNothing);

    fake.developmentMessages = [
      {'role': 'assistant', 'text': '第一段输出', 'phase': 'final_answer'},
    ];
    fake.changed.add(const {});
    await tester.pumpAndSettle();
    expect(find.text('执行中'), findsNothing);
    expect(find.text('第一段输出，更多实时内容'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('development page shows a submitted instruction immediately', (
    tester,
  ) async {
    final project = <String, dynamic>{
      'id': 'active',
      'agent': 'codex',
      'provider': 'codex',
      'title': '当前开发',
    };
    final fake = FakeNode()
      ..admin = {
        'identities': <Json>[
          {
            'name': 'codex',
            'self': 'east/codex',
            'human': false,
            'provider': 'codex',
            'peers': <Json>[],
            'rooms': <String>[],
          },
        ],
        'development': [project],
      };
    final session = createSession(fake, admin: true);
    await session.start();
    await tester.pumpWidget(
      MaterialApp(theme: linkTheme(), home: DevelopmentPage(session, project)),
    );
    await tester.pumpAndSettle();
    expect(find.byTooltip('添加附件'), findsOneWidget);
    await tester.enterText(find.byType(TextField), '手机指令立即显示');
    await tester.pump();
    expect(find.byTooltip('添加附件'), findsNothing);
    expect(find.byTooltip('插入当前'), findsOneWidget);
    await tester.tap(find.byTooltip('插入当前'));
    await tester.pumpAndSettle();
    expect(find.textContaining('手机指令立即显示'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('development page reflects the native steered receipt', (
    tester,
  ) async {
    final project = <String, dynamic>{
      'id': 'active',
      'agent': 'codex',
      'provider': 'codex',
      'title': '当前开发',
    };
    final fake = FakeNode()
      ..developmentSendState = 'steered'
      ..admin = {
        'identities': <Json>[
          {
            'name': 'codex',
            'self': 'east/codex',
            'human': false,
            'provider': 'codex',
            'peers': <Json>[],
            'rooms': <String>[],
          },
        ],
        'development': [project],
      };
    final session = createSession(fake, admin: true);
    await session.start();
    await tester.pumpWidget(
      MaterialApp(theme: linkTheme(), home: DevelopmentPage(session, project)),
    );
    await tester.pumpAndSettle();
    fake.developmentSteerPending = 1;
    fake.developmentSteerPreview = '插入当前回合';
    await tester.enterText(find.byType(TextField), '插入当前回合');
    await tester.pump();
    await tester.tap(find.byIcon(Icons.arrow_upward_rounded));
    await tester.pumpAndSettle();
    expect(find.text('插入 1 条 · 插入当前回合'), findsOneWidget);
    expect(find.byTooltip('停止当前运行'), findsOneWidget);
    expect(find.text('已提交到原生会话'), findsNothing);
    fake.developmentSteerPending = 0;
    fake.developmentSteerPreview = null;
    fake.developmentMessages = [
      {
        'role': 'user',
        'text': '插入当前回合',
        'clientRequestId': fake.writes.single['clientRequestId'],
      },
    ];
    fake.changed.add({});
    await tester.pumpAndSettle();
    expect(find.textContaining('插入当前回合'), findsOneWidget);
    expect(find.textContaining('插入 1 条'), findsNothing);
    expect(fake.writes, hasLength(1));
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('ACP presents only supported controls and keeps a busy draft', (
    tester,
  ) async {
    final project = <String, dynamic>{
      'id': 'active',
      'agent': 'pi',
      'provider': 'pi',
      'title': 'Test Pi',
    };
    final fake = FakeNode()
      ..controls = ['interrupt']
      ..admin = {
        'identities': <Json>[
          {
            'name': 'pi',
            'self': 'east/pi',
            'human': false,
            'provider': 'pi',
            'peers': <Json>[],
            'rooms': <String>[],
          },
        ],
        'development': [project],
      };
    final session = createSession(fake, admin: true);
    await session.start();
    await tester.pumpWidget(
      MaterialApp(theme: linkTheme(), home: DevelopmentPage(session, project)),
    );
    await tester.pumpAndSettle();
    expect(find.byIcon(Icons.tune_rounded), findsNothing);
    expect(find.byTooltip('停止当前运行'), findsOneWidget);
    await tester.enterText(find.byType(TextField), 'keep this');
    await tester.pump();
    expect(find.byTooltip('插入当前'), findsNothing);
    final send = find.widgetWithIcon(IconButton, Icons.arrow_upward_rounded);
    expect(tester.widget<IconButton>(send).onPressed, isNull);
    fake
      ..controls = ['model', 'effort', 'interrupt']
      ..turnState = 'idle'
      ..developmentSendState = 'busy'
      ..changed.add({});
    await tester.pumpAndSettle();
    expect(find.byTooltip('停止当前运行'), findsNothing);
    await tester.tap(find.byIcon(Icons.tune_rounded));
    await tester.pumpAndSettle();
    await tester.tap(find.textContaining('模型 ·').last);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Large'));
    await tester.pumpAndSettle();
    await tester.tap(find.byIcon(Icons.tune_rounded));
    await tester.pumpAndSettle();
    await tester.tap(find.textContaining('推理强度 ·').last);
    await tester.pumpAndSettle();
    await tester.tap(find.text('high'));
    await tester.pumpAndSettle();
    await tester.tap(send);
    await tester.pumpAndSettle();
    expect(fake.writes.single['model'], 'large');
    expect(fake.writes.single['effort'], 'high');
    expect(find.text('keep this'), findsOneWidget);
    expect(find.text('当前会话仍在运行，草稿已保留'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('development page keeps stop for an already steered input', (
    tester,
  ) async {
    final project = <String, dynamic>{
      'id': 'active',
      'agent': 'codex',
      'provider': 'codex',
      'title': '当前开发',
    };
    final fake = FakeNode()
      ..developmentSteerPending = 1
      ..admin = {
        'identities': <Json>[
          {
            'name': 'codex',
            'self': 'east/codex',
            'human': false,
            'provider': 'codex',
            'peers': <Json>[],
            'rooms': <String>[],
          },
        ],
        'development': [project],
      };
    final session = createSession(fake, admin: true);
    await session.start();
    await tester.pumpWidget(
      MaterialApp(theme: linkTheme(), home: DevelopmentPage(session, project)),
    );
    await tester.pumpAndSettle();
    expect(find.byIcon(Icons.skip_next_rounded), findsNothing);
    expect(find.byIcon(Icons.stop_circle_outlined), findsOneWidget);
    expect(find.byTooltip('停止当前运行'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('development sends each waiting instruction to the Node', (
    tester,
  ) async {
    final project = <String, dynamic>{
      'id': 'active',
      'agent': 'codex',
      'provider': 'codex',
      'title': '当前开发',
    };
    final fake = FakeNode()
      ..admin = {
        'identities': <Json>[
          {
            'name': 'codex',
            'self': 'east/codex',
            'human': false,
            'provider': 'codex',
            'peers': <Json>[],
            'rooms': <String>[],
          },
        ],
        'development': [project],
      };
    final session = createSession(fake, admin: true);
    await session.start();
    await tester.pumpWidget(
      MaterialApp(theme: linkTheme(), home: DevelopmentPage(session, project)),
    );
    await tester.pumpAndSettle();

    await tester.enterText(find.byType(TextField), '第一条排队指令');
    await tester.pump();
    await tester.tap(find.byTooltip('插入当前'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), '第二条排队指令');
    await tester.pump();
    await tester.tap(find.byTooltip('插入当前'));
    await tester.pumpAndSettle();

    final sends = fake.writes.where((item) => item['text'] != null).toList();
    expect(sends.map((item) => item['text']), ['第一条排队指令', '第二条排队指令']);
    expect(find.textContaining('第一条排队指令'), findsNothing);
    expect(find.textContaining('第二条排队指令'), findsOneWidget);
    expect(find.textContaining('等待队列'), findsOneWidget);
    expect(find.textContaining('等待中的指令'), findsNothing);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('development reconciles the native echo into one visible row', (
    tester,
  ) async {
    final project = <String, dynamic>{
      'id': 'active',
      'agent': 'codex',
      'provider': 'codex',
      'title': '当前开发',
    };
    final fake = FakeNode()
      ..echoNativeMessageOnDevelopmentSend = true
      ..admin = {
        'identities': <Json>[
          {
            'name': 'codex',
            'self': 'east/codex',
            'human': false,
            'provider': 'codex',
            'peers': <Json>[],
            'rooms': <String>[],
          },
        ],
        'development': [project],
      };
    final session = createSession(fake, admin: true);
    await session.start();
    await tester.pumpWidget(
      MaterialApp(theme: linkTheme(), home: DevelopmentPage(session, project)),
    );
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), '只显示一次');
    await tester.pump();
    await tester.tap(find.byTooltip('插入当前'));
    await tester.pumpAndSettle();
    expect(find.text('只显示一次'), findsOneWidget);
    expect(find.textContaining('等待中的指令'), findsNothing);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('development removes a queue row already present in history', (
    tester,
  ) async {
    final project = <String, dynamic>{
      'id': 'active',
      'agent': 'codex',
      'provider': 'codex',
      'title': '当前开发',
    };
    final fake = FakeNode()
      ..developmentMessages = [
        {'role': 'user', 'text': '已经执行的指令', 'clientRequestId': 'old-native-id'},
      ]
      ..developmentQueue = [
        {
          'text': '已经执行的指令',
          'clientRequestId': 'old-native-id',
          'delivery': 'queued',
          'origin': 'native',
        },
      ]
      ..admin = {
        'identities': <Json>[
          {
            'name': 'codex',
            'self': 'east/codex',
            'human': false,
            'provider': 'codex',
            'peers': <Json>[],
            'rooms': <String>[],
          },
        ],
        'development': [project],
      };
    final session = createSession(fake, admin: true);
    await session.start();
    await tester.pumpWidget(
      MaterialApp(theme: linkTheme(), home: DevelopmentPage(session, project)),
    );
    await tester.pumpAndSettle();
    expect(find.text('已经执行的指令'), findsOneWidget);
    expect(find.textContaining('等待中的指令'), findsNothing);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('development page can stop the current turn explicitly', (
    tester,
  ) async {
    final project = <String, dynamic>{
      'id': 'active',
      'agent': 'codex',
      'provider': 'codex',
      'title': '当前开发',
    };
    final fake = FakeNode()
      ..admin = {
        'identities': <Json>[
          {
            'name': 'codex',
            'self': 'east/codex',
            'human': false,
            'provider': 'codex',
            'peers': <Json>[],
            'rooms': <String>[],
          },
        ],
        'development': [project],
      };
    final session = createSession(fake, admin: true);
    await session.start();
    await tester.pumpWidget(
      MaterialApp(theme: linkTheme(), home: DevelopmentPage(session, project)),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('停止当前运行'));
    await tester.pumpAndSettle();
    expect(find.text('停止当前运行？'), findsOneWidget);
    await tester.tap(find.text('停止当前').last);
    await tester.pumpAndSettle();
    expect(fake.methods, contains(Wire.developmentInterrupt));
    expect(find.textContaining('当前运行已停止'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('development hard refresh resyncs the Node and project', (
    tester,
  ) async {
    final project = <String, dynamic>{
      'id': 'active',
      'agent': 'codex',
      'provider': 'codex',
      'title': '当前开发',
    };
    final fake = FakeNode()
      ..admin = {
        'identities': <Json>[
          {
            'name': 'codex',
            'self': 'east/codex',
            'human': false,
            'provider': 'codex',
            'peers': <Json>[],
            'rooms': <String>[],
          },
        ],
        'development': [project],
      };
    final session = createSession(fake, admin: true);
    await session.start();
    await tester.pumpWidget(
      MaterialApp(theme: linkTheme(), home: DevelopmentPage(session, project)),
    );
    await tester.pumpAndSettle();
    fake.methods.clear();
    await tester.tap(find.byTooltip('重新读取最新进度'));
    await tester.pumpAndSettle();
    expect(fake.methods, contains(Wire.developmentRead));
    expect(fake.methods, contains(Wire.syncSnapshot));
    await tester.pumpWidget(const SizedBox());
  });

  test(
    'NodeSession coalesces project reads and retries a stale response',
    () async {
      final project = <String, dynamic>{
        'id': 'active',
        'agent': 'codex',
        'provider': 'codex',
        'title': '当前开发',
      };
      final fake = FakeNode()
        ..admin = {
          'identities': <Json>[
            {
              'name': 'codex',
              'self': 'east/codex',
              'human': false,
              'provider': 'codex',
              'peers': <Json>[],
              'rooms': <String>[],
            },
          ],
          'development': [project],
        };
      final session = createSession(fake, admin: true);
      await session.start();
      fake.methods.clear();
      final pages = await Future.wait([
        session.readProject('active'),
        session.readProject('active'),
      ]);
      expect(pages, hasLength(2));
      expect(
        fake.methods.where((method) => method == Wire.developmentRead),
        hasLength(1),
      );

      fake.methods.clear();
      fake.projectPause = Completer<void>();
      final pending = session.readProject('active');
      await Future<void>.delayed(Duration.zero);
      fake.changed.add(const {});
      fake.projectPause!.complete();
      await pending;
      expect(
        fake.methods.where((method) => method == Wire.developmentRead),
        hasLength(2),
      );
    },
  );

  test('a lost direct write is never replayed on the fallback', () async {
    final relay = FakeNode()..p2p = 'cloudflare';
    final direct = FakeNode();
    final channel = AutoChannel(relay, (source, mode) async {
      expect(source, relay);
      expect(mode, 'cloudflare');
      return direct;
    });
    addTearDown(channel.close);
    final switched = channel.changes.first;
    await channel.call(Wire.eventsSubscribe);
    await switched.timeout(const Duration(seconds: 1));
    expect(channel.direct, isTrue);
    direct.pause = Completer();
    direct.dropReceipt = true;
    final pending = channel.call(Wire.messageSend);
    final fallback = channel.changes.first;
    direct.close();
    await fallback.timeout(const Duration(seconds: 1));
    direct.pause!.complete();
    await expectLater(pending, throwsA(isA<LinkError>()));
    expect(channel.direct, isFalse);
    expect(relay.writes, isEmpty);
    await channel.call(Wire.syncSnapshot);
    expect(relay.methods, [Wire.eventsSubscribe, Wire.syncSnapshot]);
  });

  test('direct stays usable when the Hub goes offline', () async {
    final relay = FakeNode()..p2p = 'host';
    final direct = FakeNode();
    final channel = AutoChannel(relay, (_, _) async => direct);
    addTearDown(channel.close);
    final switched = channel.changes.first;
    await channel.call(Wire.eventsSubscribe);
    await switched.timeout(const Duration(seconds: 1));
    relay.close();
    await Future<void>.delayed(Duration.zero);
    await channel.call(Wire.messageSend);
    expect(direct.writes, hasLength(1));
    direct.close();
    await channel.closed.timeout(const Duration(seconds: 1));
  });

  test('legacy Node or failed ICE keeps the authenticated relay', () async {
    for (final mode in [null, 'host']) {
      final relay = FakeNode()..p2p = mode;
      int attempts = 0;
      final channel = AutoChannel(relay, (_, _) async {
        attempts++;
        throw const LinkError('offline');
      });
      addTearDown(channel.close);
      await channel.call(Wire.eventsSubscribe);
      await channel.call(Wire.messageSend);
      expect(attempts, mode == null ? 0 : 1);
      expect(channel.direct, isFalse);
      expect(relay.writes, hasLength(1));
    }
  });

  test('each scanned node supplies its own Hub, without a shared default', () {
    for (final url in [
      'wss://first.example/link',
      'wss://second.example:9876/link',
    ]) {
      final qr = {...ticket(), 'admin': true, 'hub': url};
      final endpoint = Invitation.parse(jsonEncode(qr)).endpoint;
      final device = generateDevice(endpoint).approved();
      expect(Device.restore(device.serialize()).endpoint.hub, url);
      expect(device.endpoint.admin, isTrue);
      expect(
        () => Invitation.parse(jsonEncode({...qr, 'hub': ''})),
        throwsA(isA<LinkError>()),
      );
      expect(
        () => Invitation.parse(jsonEncode({...qr, 'writable': false})),
        throwsA(isA<LinkError>()),
      );
    }
  });

  test(
    'a legacy phone cannot acquire admin operations from snapshot fields',
    () async {
      final fake = FakeNode()..admin = {};
      final old = createSession(fake);
      await old.start();
      expect(old.admin, isNull);
      await expectLater(old.manage('identity', {}), throwsA(isA<LinkError>()));
      expect(fake.methods, isNot(contains(Wire.adminAction)));
    },
  );

  testWidgets(
    'admin accepts an incoming request for a selected Agent and sends as it',
    (tester) async {
      final fake = FakeNode()
        ..admin = {
          'identities': [
            for (final name in ['robin', 'bot'])
              <String, dynamic>{
                'name': name,
                'self': 'east/$name',
                'human': name == 'robin',
                'rooms': <String>[],
                'peers': [
                  <String, dynamic>{
                    'address': peer,
                    'allowedIncomingTasks': <String>[],
                  },
                ],
              },
          ],
          'devices': <Json>[],
          'membership': <String, dynamic>{
            'number': '1234-5678',
            'online': true,
          },
          'pairing': <String, dynamic>{
            'id': 'req',
            'status': 'confirm',
            'selectable': true,
            'peer': 'west/bot',
            'fingerprint': ticket()['fingerprint'],
          },
        };
      final session = createSession(fake, admin: true);
      await session.start();
      await tester.pumpWidget(
        MaterialApp(theme: linkTheme(), home: AdminPage(session)),
      );
      await tester.pumpAndSettle();
      expect(find.text('节点管理员'), findsNothing);
      expect(find.text('选择 Agent'), findsOneWidget);
      await tester.tap(find.text('选择身份并同意'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('east/bot'));
      await tester.pumpAndSettle();
      expect(fake.writes.single, {
        'operation': 'decision',
        'data': {'id': 'req', 'action': 'approve', 'name': 'bot'},
      });
      await session.selectIdentity('bot');
      await session.send(peer, 'ok');
      expect(fake.writes.last['asIdentity'], 'bot');
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
    },
  );
  testWidgets('chat grant is independent of the allowed task list', (
    tester,
  ) async {
    final fake = FakeNode()
      ..admin = {
        'identities': [
          for (final name in ['robin', 'bot'])
            <String, dynamic>{
              'name': name,
              'self': 'east/$name',
              'human': name == 'robin',
              'rooms': <String>[],
              'peers': [
                <String, dynamic>{
                  'address': peer,
                  'allowedIncomingTasks': <String>[],
                  if (name == 'bot') 'autoReply': false,
                },
              ],
            },
        ],
        'devices': <Json>[],
        'membership': <String, dynamic>{'online': true},
      };
    final session = createSession(fake, admin: true);
    await session.start();
    await session.selectIdentity('bot');
    await tester.pumpWidget(
      MaterialApp(theme: linkTheme(), home: AdminPage(session)),
    );
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text(peer));
    await tester.tap(find.text(peer));
    await tester.pumpAndSettle();
    await tester.tap(find.text('私信自动回复'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('保存'));
    await tester.pumpAndSettle();
    expect(fake.writes.single, {
      'operation': 'contact',
      'data': {
        'name': 'bot',
        'address': peer,
        'allowed': [],
        'autoReply': true,
      },
    });
    expect(tester.takeException(), isNull);
  });

  test(
    'switching identities isolates drafts, pending replies and history',
    () async {
      final fake = FakeNode()
        ..admin = {
          'identities': [
            for (final name in ['robin', 'bot'])
              <String, dynamic>{
                'name': name,
                'self': 'east/$name',
                'rooms': <String>[],
                'peers': [
                  <String, dynamic>{'address': peer},
                ],
              },
          ],
        };
      final session = createSession(fake, admin: true);
      await session.start();
      fake.pause = Completer<void>();
      final sending = session.send(peer, 'from robin');
      expect(session.awaitingReceipt, isTrue);
      await expectLater(
        session.selectIdentity('bot'),
        throwsA(isA<LinkError>()),
      );
      await expectLater(
        session.send(peer, 'duplicate'),
        throwsA(isA<LinkError>()),
      );
      fake.pause!.complete();
      await sending;
      expect(session.awaitingReceipt, isFalse);
      await Future<void>.delayed(Duration.zero);
      session.keepDraft(peer, 'th1', (
        text: 'robin',
        capability: null,
        reply: question,
      ));
      fake.pause = Completer<void>();
      final older = session.older(peer);
      final caseResult = expectLater(
        session.readCase('case1', 0),
        throwsA(isA<LinkError>()),
      );
      await session.selectIdentity('bot');
      fake.pause!.complete();
      await Future.wait([older, caseResult]);
      expect(session.history[peer]!.events.single['eventId'], 'q1');
      expect(fake.writes.single['asIdentity'], isNull);
      expect(session.draft(peer, 'th1'), isNull);
      session.keepDraft(peer, 'th1', (
        text: 'bot',
        capability: 'review',
        reply: null,
      ));
      await session.selectIdentity('robin');
      expect(session.draft(peer, 'th1')?.text, 'robin');
      expect(session.draft(peer, 'th1')?.reply?['eventId'], 'q1');
      await session.selectIdentity('bot');
      expect(session.draft(peer, 'th1')?.capability, 'review');
    },
  );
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
      expect((await restored.storage.readAll()).length, 2);
      restored.dispose();
      workspace.dispose();
    },
  );

  test('Work model upgrade clears the old timeline cache once', () async {
    FlutterSecureStorage.setMockInitialValues({
      'link.cache.old.meta': '{"actor":"east/robin","peer":"west/bot"}',
      'link.cache.old.1': '{"event":{"kind":"message"}}',
      'link.seen.old': '[]',
    });
    final workspace = Workspace();
    await workspace.load();
    final records = await workspace.storage.readAll();
    expect(records.keys, [cacheSchemaKey]);
    expect(records[cacheSchemaKey], cacheSchemaVersion);
    workspace.dispose();
  });

  test(
    'notifications refresh receipts, keep paged messages and honor write revocation',
    () async {
      final fake = FakeNode();
      final session = createSession(fake);
      await session.start();
      expect(fake.methods.first, Wire.eventsSubscribe);
      await session.older(peer);
      expect(session.history[peer]!.events.length, 2);
      session.keepDraft(peer, null, (
        text: 'pending',
        capability: null,
        reply: null,
      ));
      fake.writable = false;
      fake.revision++;
      fake.changed.add(const {});
      await Future<void>.delayed(Duration.zero);
      expect(session.history[peer]!.events.last['text'], '追问 2');
      expect(session.history[peer]!.events.first['eventId'], 'old');
      expect(session.canSend, isFalse);
      expect(session.canDraft, isFalse);
      expect(session.draft(peer, null), isNull);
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
      expect(fake.methods, isNot(contains(Wire.taskCreate)));
      expect(fake.methods, contains(Wire.messageSend));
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
    expect(find.byType(TextField), findsNothing);
    expect(find.text('扫描二维码'), findsOneWidget);
    expect(find.text('查看绑定信息'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'recent topics open the selected thread and new chats send ordinary messages',
    (tester) async {
      tester.view.physicalSize = const Size(360, 740);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      final fake = FakeNode()..threads = true;
      final session = createSession(fake);
      await session.start();
      session.history[peer] = History([
        {
          ...question,
          'threadId': 'previous',
          'text': '之前的消息',
          'eventId': 'other',
          'work': {
            ...question['work'] as Json,
            'id': 'other',
            'threadId': 'previous',
          },
          '_seq': 7,
        },
        {
          ...question,
          'text': '最新讨论',
          'work': {...question['work'] as Json, 'id': 'q1'},
          '_seq': 9,
        },
      ], null);
      expect(cachedTopics(session, peer).keys, ['previous', 'th1']);
      await tester.pumpWidget(
        MaterialApp(
          theme: linkTheme(),
          home: Scaffold(
            body: PageList(
              children: [ChatHeader(session), ...recentChats(session)],
            ),
          ),
        ),
      );
      expect(find.text('之前的消息'), findsNothing);
      expect(find.text(peer), findsOneWidget);
      await tester.tap(find.text('2 个会话'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('之前的消息'));
      await tester.pumpAndSettle();
      expect(fake.reads.last['threadId'], 'previous');
      expect(find.text('最新讨论'), findsNothing);
      await tester.enterText(find.byType(TextField), 'continue');
      await tester.tap(find.widgetWithText(FilledButton, '发送'));
      await tester.pumpAndSettle();
      expect(fake.writes.single['threadId'], 'previous');
      await tester.pageBack();
      await tester.pumpAndSettle();
      await tester.tap(find.text('新会话'));
      await tester.pumpAndSettle();
      await tester.tap(
        find.descendant(
          of: find.byType(BottomSheet),
          matching: find.text(peer),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('之前的消息'), findsNothing);
      expect(fake.writes, hasLength(1));
      await tester.enterText(find.byType(TextField), 'hello');
      await tester.tap(find.widgetWithText(FilledButton, '发送'));
      await tester.pumpAndSettle();
      final sent = fake.writes.last;
      expect(sent['to'], peer);
      expect(sent['threadId'], startsWith('t-'));
      expect(sent.keys, isNot(contains('capability')));
      expect(sent.keys, isNot(contains('replyTo')));
      expect(fake.methods.where((m) => m == Wire.messageSend), hasLength(2));
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'select, continue, and start a thread without changing the inbox',
    (tester) async {
      final fake = FakeNode()..threads = true;
      final session = createSession(fake);
      await session.start();
      await tester.pumpWidget(
        MaterialApp(
          theme: linkTheme(),
          home: Conversation(session: session, peer: peer, focus: question),
        ),
      );
      await tester.pumpAndSettle();
      expect(fake.reads.last['threadId'], 'th1');
      expect(find.byTooltip('取消回复'), findsOneWidget);
      await tester.showKeyboard(find.byType(TextField));
      final inputFocus = tester
          .widget<TextField>(find.byType(TextField))
          .focusNode!;
      expect(inputFocus.hasFocus, isTrue);
      expect(tester.testTextInput.isVisible, isTrue);
      await tester.tap(find.byTooltip('切换会话'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('以前的讨论'));
      await tester.pumpAndSettle();
      expect(tester.testTextInput.isVisible, isFalse);
      expect(inputFocus.hasFocus, isFalse);
      expect(find.text('之前的消息'), findsWidgets);
      expect(find.text('追问 1'), findsNothing);
      expect(find.byTooltip('取消回复'), findsNothing);
      await tester.enterText(find.byType(TextField), 'continue');
      await tester.tap(find.widgetWithText(FilledButton, '发送'));
      await tester.pumpAndSettle();
      expect(fake.writes.single['threadId'], 'previous');
      expect(fake.writes.single.containsKey('replyTo'), isFalse);
      await tester.tap(find.byTooltip('切换会话'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('新建会话'));
      await tester.pumpAndSettle();
      expect(fake.writes.length, 1);
      expect(find.text('之前的消息'), findsNothing);
      final fresh = fake.reads.last['threadId'];
      expect(fresh, startsWith('t-'));
      expect(find.byTooltip('发起任务'), findsNothing);
      await tester.enterText(find.byType(TextField), 'new job');
      await tester.tap(find.widgetWithText(FilledButton, '发送'));
      await tester.pumpAndSettle();
      expect(fake.writes.last['threadId'], fresh);
      expect(fake.writes.last.containsKey('caseId'), isFalse);
      expect(session.history[peer]!.events.single['threadId'], 'th1');
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'chat needs only a message, including after answering a question',
    (tester) async {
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
      await tester.tap(find.widgetWithText(FilledButton, '发送'));
      await tester.pumpAndSettle();
      expect(fake.writes.single['replyTo'], 'q1');
      expect(find.byTooltip('发起任务'), findsNothing);
      await tester.enterText(find.byType(TextField), 'compile');
      await tester.tap(find.widgetWithText(FilledButton, '发送'));
      await tester.pumpAndSettle();
      expect(fake.writes.last.containsKey('capability'), isFalse);
      expect(fake.writes.last['text'], 'compile');
      expect(tester.takeException(), isNull);
    },
  );
  testWidgets(
    'case notifications land in a writable chat and keep the thread across turns',
    (tester) async {
      final fake = FakeNode()..threads = true;
      final session = createSession(fake);
      await session.start();
      await tester.pumpWidget(
        MaterialApp(
          theme: linkTheme(),
          home: Conversation(
            session: session,
            peer: peer,
            focus: {
              ...question,
              'kind': 'result',
              'eventId': 'result-id',
              'work': {
                'id': 'result-id',
                'type': 'result',
                'state': 'completed',
                'threadId': 'th1',
                'taskId': null,
              },
            },
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.byType(CasePage), findsNothing);
      expect(fake.methods, isNot(contains(Wire.caseGet)));
      for (final message in ['第一条消息', '继续讨论']) {
        await tester.enterText(find.byType(TextField), message);
        await tester.tap(find.widgetWithText(FilledButton, '发送'));
        await tester.pumpAndSettle();
        expect(fake.writes.last['text'], message);
        expect(fake.writes.last['threadId'], 'th1');
        expect(fake.writes.last.keys, isNot(contains('replyTo')));
        expect(fake.writes.last.keys, isNot(contains('caseId')));
      }
      expect(fake.writes, hasLength(2));
      await tester.tap(find.text('协作记录'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('回到会话发消息'));
      await tester.pumpAndSettle();
      expect(find.byType(CasePage), findsNothing);
      expect(find.byType(TextField), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'offline draft survives leaving and reconnecting without automatic send',
    (tester) async {
      final fake = FakeNode()..threads = true;
      final second = FakeNode()..threads = true;
      final transports = [fake, second];
      final session = NodeSession(
        Device(Endpoint(ticket()), 'cert', 'key', 'route', pending: false),
        connect: (_) async => transports.removeAt(0),
      );
      addTearDown(session.dispose);
      await session.start();
      await tester.pumpWidget(
        MaterialApp(
          theme: linkTheme(),
          home: Scaffold(
            body: ListenableBuilder(
              listenable: session,
              builder: (_, _) => PageList(children: recentChats(session)),
            ),
          ),
        ),
      );
      await tester.tap(find.text(peer));
      await tester.pumpAndSettle();
      fake.close();
      await tester.pumpAndSettle();
      expect(session.online, isFalse);
      await tester.enterText(find.byType(TextField), '写到一半的草稿');
      expect(
        tester
            .widget<FilledButton>(find.widgetWithText(FilledButton, '发送'))
            .onPressed,
        isNull,
      );
      await tester.pageBack();
      await tester.pumpAndSettle();
      expect(find.textContaining('草稿 ·'), findsOneWidget);
      await tester.tap(find.text(peer));
      await tester.pumpAndSettle();
      expect(
        tester.widget<TextField>(find.byType(TextField)).controller!.text,
        '写到一半的草稿',
      );
      await session.start();
      await tester.pumpAndSettle();
      expect(second.writes, isEmpty);
      await tester.tap(find.widgetWithText(FilledButton, '发送'));
      await tester.pumpAndSettle();
      expect(second.writes.single['text'], '写到一半的草稿');
      expect(second.writes.single['threadId'], 'th1');
      expect(session.draft(peer, 'th1'), isNull);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'a new topic never inherits another draft and read-only users cannot send',
    (tester) async {
      final fake = FakeNode()..threads = true;
      final session = createSession(fake);
      await session.start();
      await tester.pumpWidget(
        MaterialApp(
          theme: linkTheme(),
          home: Conversation(session: session, peer: peer),
        ),
      );
      await tester.pumpAndSettle();
      await tester.enterText(find.byType(TextField), '留在第一条会话');
      await tester.tap(find.text('新会话'));
      await tester.pumpAndSettle();
      expect(find.text('留在第一条会话'), findsNothing);
      expect(fake.writes, isEmpty);
      await tester.tap(find.byTooltip('切换会话'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('当前主题'));
      await tester.pumpAndSettle();
      expect(
        tester.widget<TextField>(find.byType(TextField)).controller!.text,
        '留在第一条会话',
      );
      fake.writable = false;
      await session.refresh();
      await tester.pumpAndSettle();
      expect(tester.widget<TextField>(find.byType(TextField)).enabled, isFalse);
      expect(
        tester
            .widget<FilledButton>(find.widgetWithText(FilledButton, '发送'))
            .onPressed,
        isNull,
      );
      expect(fake.writes, isEmpty);
      expect(tester.takeException(), isNull);
    },
  );
}
