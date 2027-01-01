import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:link_app/cache.dart';
import 'package:link_app/development.dart';
import 'package:link_app/identity.dart';
import 'package:link_app/session.dart';
import 'package:link_app/wire.dart';
import 'package:link_app/work_controller.dart';
import 'package:link_app/work_queue.dart';

import 'app_test.dart' show FakeNode, ticket;

class QueueNode extends FakeNode {
  int? total;
  @override
  Future<Json> call(String method, [Json params = const {}]) async {
    final page = await super.call(method, params);
    if (method == Wire.developmentRead && total != null) page['queued'] = total;
    return page;
  }
}

void main() {
  const storage = FlutterSecureStorage();
  late QueueNode fake;
  late DeviceCache cache;
  late NodeSession node;

  void prepare() {
    FlutterSecureStorage.setMockInitialValues({});
    cache = DeviceCache(storage, 'binding');
    fake = QueueNode()
      ..admin = {
        'identities': <Json>[],
        'development': <Json>[
          {'id': 's', 'provider': 'codex', 'agent': 'codex', 'title': 'work'},
        ],
      };
    node = NodeSession(
      Device(
        Endpoint({...ticket(), 'admin': true}),
        'cert',
        'key',
        'route',
        pending: false,
      ),
      cache: cache,
      connect: (_) async => fake,
    );
    addTearDown(node.dispose);
  }

  test('changing a preview does not rewrite secure history storage', () async {
    prepare();
    await node.start();
    final work = WorkController(node, 's', 'codex');
    addTearDown(work.dispose);
    await work.start();
    await Future<void>.delayed(Duration.zero);
    final saved = cache.development('s');
    expect(saved, isNotNull);
    fake.developmentSteerPending = 1;
    fake.developmentSteerPreview = 'transient preview';
    await work.refresh();
    await Future<void>.delayed(Duration.zero);
    expect(work.steerPreview, 'transient preview');
    expect(cache.development('s'), same(saved));
    fake.developmentMessages = [
      {'role': 'user', 'text': 'committed input'},
    ];
    await work.refresh();
    await Future<void>.delayed(Duration.zero);
    expect(
      (cache.development('s')!['messages'] as List).last['text'],
      'committed input',
    );
  });

  test(
    'old phone cache cannot reinstate acknowledgments or a queue after restart',
    () async {
      prepare();
      final old = <String, dynamic>{
        'share': 's',
        'state': 'running',
        'queued': 2,
        'queue': [
          {'text': 'old'},
          {'text': 'older'},
        ],
        'messages': [
          {'role': 'user', 'text': 'cached input'},
        ],
        'pending': [
          for (final d in [
            'accepted',
            'steered',
            'queued',
            'sending',
            'unknown',
          ])
            {
              'role': 'user',
              'text': 'input $d',
              'clientRequestId': d,
              'delivery': d,
            },
        ],
        'changedAt': DateTime.now().millisecondsSinceEpoch ~/ 1000,
      };
      await cache.restore({'link.cache.binding..dev.s': jsonEncode(old)});
      fake.developmentMessages = [
        for (int i = 0; i < 24; i++)
          {'role': 'user', 'entryId': '$i', 'text': 'recent $i'},
      ];
      await node.start();
      final work = WorkController(node, 's', 'codex');
      addTearDown(work.dispose);
      expect(work.entries.single['text'], 'cached input');
      expect(work.queue, isEmpty);
      expect(work.queued, 0);
      for (final state in ['running', 'idle', 'running']) {
        fake.turnState = state;
        await work.refresh(force: true);
        expect(work.queued, 0);
        expect(work.unconfirmed.map((r) => r['clientRequestId']), [
          'sending',
          'unknown',
        ]);
      }
      fake.developmentQueue = [
        {'text': 'input sending', 'clientRequestId': 'sending'},
      ];
      await work.refresh();
      expect(work.queued, 1);
      final item = work.unconfirmed.single;
      work.dismissUnconfirmed(item);
      await Future<void>.delayed(Duration.zero);
      final restored = DeviceCache(storage, 'binding');
      await restored.restore(await storage.readAll());
      final saved = restored.development('s')!;
      expect(saved['pending'], isEmpty);
      expect(saved.containsKey('queue'), isFalse);
      expect(saved['messages'], isNotEmpty);
      expect(work.queued, 1);
      expect(fake.writes, isEmpty);
    },
  );

  testWidgets(
    'native count can exceed previews and the review sheet never controls execution',
    (t) async {
      prepare();
      fake.total = 10;
      fake.developmentQueue = [
        for (int i = 0; i < 8; i++)
          {'text': 'command $i', 'clientRequestId': 'id$i'},
      ];
      await node.start();
      final work = WorkController(node, 's', 'opencode');
      await work.start();
      expect(work.queued, 10);
      expect(work.queue.length, 8);
      fake.developmentSendState = 'unknown';
      await work.submit('maybe sent');
      expect(work.queued, 10);
      expect(work.unconfirmed.single['text'], 'maybe sent');
      await t.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: ListenableBuilder(
              listenable: work,
              builder: (_, _) => WorkQueue(work),
            ),
          ),
        ),
      );
      await t.tap(find.textContaining('等待队列 · 10 条'));
      await t.pumpAndSettle();
      expect(find.text('maybe sent'), findsOneWidget);
      await t.tap(find.byTooltip('仅清除此提示'));
      await t.pumpAndSettle();
      expect(work.unconfirmed, isEmpty);
      expect(work.queued, 10);
      expect(fake.writes, hasLength(1));
      expect(fake.writes.single['text'], 'maybe sent');
      await t.pumpWidget(const SizedBox());
      work.dispose();
    },
  );

  test('receipts are not queues and ambiguous input never replays', () async {
    prepare();
    await node.start();
    final work = WorkController(node, 's', 'codex');
    addTearDown(work.dispose);
    await work.start();
    for (final d in ['accepted', 'steered', 'unknown']) {
      fake.developmentSendState = d;
      await work.submit('text $d');
      expect(work.queue, isEmpty);
      expect(work.queued, 0);
    }
    final lost = work.unconfirmed.single;
    // A different device typed the same words. Without the original ID this
    // cannot resolve an uncertain submission.
    fake.developmentMessages = [
      {'role': 'user', 'text': lost['text']},
    ];
    await work.refresh(force: true);
    expect(work.unconfirmed.single, lost);
    fake.developmentSendState = 'accepted';
    await work.submit('different');
    expect(fake.writes.last['clientRequestId'], isNot(lost['clientRequestId']));
    fake.developmentMessages = [
      {...lost, 'role': 'user'},
    ];
    await work.refresh();
    expect(work.unconfirmed, isEmpty);
    expect(fake.writes, hasLength(4));
  });
  test(
    'a rebuild needs a fresh nonempty snapshot and never touches another session',
    () async {
      prepare();
      for (final id in ['s', 'other']) {
        await cache.mergeDevelopment(id, {
          'state': 'idle',
          'messages': [
            {'role': 'user', 'text': 'old-$id'},
          ],
        });
      }
      await node.start();
      final work = WorkController(node, 's', 'codex');
      addTearDown(work.dispose);
      await work.start();
      fake.developmentSendState = 'unknown';
      await work.submit('keep if ambiguous');
      expect(await work.refresh(force: true, replace: true), isFalse);
      expect(work.entries.single['text'], 'old-s');
      fake.turnState = 'offline';
      expect(await work.refresh(force: true, replace: true), isFalse);
      expect(work.entries.single['text'], 'old-s');
      fake.turnState = 'running';
      fake.developmentMessages = [
        {'role': 'user', 'text': 'current', 'entryId': 'current'},
      ];
      fake.developmentQueue = [
        {'text': 'native command', 'clientRequestId': 'queue-1'},
      ];
      expect(await work.refresh(force: true, replace: true), isTrue);
      expect(work.entries.single['text'], 'current');
      expect(work.queued, 1);
      expect(work.unconfirmed.single['text'], 'keep if ambiguous');
      final restored = DeviceCache(storage, 'binding');
      await restored.restore(await storage.readAll());
      expect(
        (restored.development('s')!['messages'] as List).single['text'],
        'current',
      );
      expect(
        (restored.development('other')!['messages'] as List).single['text'],
        'old-other',
      );
      expect(fake.writes, hasLength(1));
    },
  );

  testWidgets(
    'session settings resync keeps the draft and never stops the Agent',
    (t) async {
      prepare();
      fake.developmentMessages = [
        {
          'role': 'assistant',
          'text': 'original result',
          'phase': 'final_answer',
        },
      ];
      await node.start();
      await t.pumpWidget(
        MaterialApp(home: DevelopmentPage(node, node.projects.single)),
      );
      await t.pumpAndSettle();
      await t.enterText(find.byType(TextField), 'keep this draft');
      await t.tap(find.byTooltip('会话设置'));
      await t.pumpAndSettle();
      await t.tap(find.text('重新同步本会话'));
      await t.pumpAndSettle();
      fake.developmentMessages = [
        {'role': 'assistant', 'text': 'fresh result', 'phase': 'final_answer'},
      ];
      await t.tap(find.text('重新同步'));
      await t.pumpAndSettle();
      expect(find.textContaining('fresh result'), findsOneWidget);
      expect(find.textContaining('original result'), findsNothing);
      expect(
        t.widget<TextField>(find.byType(TextField)).controller!.text,
        'keep this draft',
      );
      expect(fake.writes, isEmpty);
      await t.pumpWidget(const SizedBox());
    },
  );
  for (final provider in ['opencode', 'codex']) {
    testWidgets(
      '$provider projects both native queues and clears stale previews after reconnect',
      (t) async {
        prepare();
        fake.developmentQueue = [
          {'text': 'first queue', 'clientRequestId': 'q1'},
          {'text': 'last queue', 'clientRequestId': 'q2'},
        ];
        fake.developmentSteerPending = 2;
        fake.developmentSteerPreview = 'steer newest';
        await node.start();
        final work = WorkController(node, 's', provider);
        await work.start();
        await t.pumpWidget(
          MaterialApp(
            home: Scaffold(
              body: ListenableBuilder(
                listenable: work,
                builder: (_, _) => WorkQueue(work),
              ),
            ),
          ),
        );
        expect(find.text('插入 2 条 · 排队 2 条 · steer newest'), findsOneWidget);
        await t.tap(find.textContaining('steer newest'));
        await t.pumpAndSettle();
        expect(find.text('插入当前回合 · 2 条'), findsOneWidget);
        expect(find.text('等待队列 · 2 条'), findsOneWidget);
        Navigator.of(t.element(find.text('插入当前回合 · 2 条'))).pop();
        await t.pumpAndSettle();
        fake.developmentSteerPreview = 'different steer';
        await work.refresh();
        await t.pump();
        expect(find.textContaining('different steer'), findsOneWidget);
        fake.developmentSteerPending = 0;
        await work.refresh();
        await t.pump();
        expect(find.textContaining('插入'), findsNothing);
        expect(find.textContaining('last queue'), findsOneWidget);
        fake.developmentSteerPending = 1;
        fake.developmentQueue = [];
        await work.refresh();
        await t.pump();
        expect(work.queued, 0);
        expect(find.text('插入 1 条 · different steer'), findsOneWidget);
        // A three-button Android navigation bar must not cover the last line.
        final scale = t.view.devicePixelRatio;
        t.view.padding = FakeViewPadding(bottom: 48 * scale);
        addTearDown(t.view.resetPadding);
        await t.pump();
        await t.tap(find.textContaining('different steer'));
        await t.pumpAndSettle();
        expect(
          t.getBottomLeft(find.text('最近一条')).dy,
          lessThanOrEqualTo(t.view.physicalSize.height / scale - 48),
        );
        Navigator.of(t.element(find.text('最近一条'))).pop();
        await t.pumpAndSettle();
        expect(cache.development('s')!.containsKey('steerPreview'), isFalse);
        final fresh = WorkController(node, 's', provider);
        expect(fresh.steerPending, 0);
        expect(fresh.steerPreview, isNull);
        fresh.dispose();
        fake.close();
        await t.pumpAndSettle();
        expect(work.steerPending, 0);
        expect(find.textContaining('different steer'), findsNothing);
        expect(fake.writes, isEmpty);
        await t.pumpWidget(const SizedBox());
        work.dispose();
      },
    );
  }
}
