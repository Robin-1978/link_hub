import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:link_app/cache.dart';
import 'package:link_app/identity.dart';
import 'package:link_app/inbox.dart';
import 'package:link_app/session.dart';
import 'package:link_app/wire.dart';

import 'app_test.dart' show FakeNode, ticket, peer, question;

const actor = 'east/robin';
const now = 1800000000;
const secure = FlutterSecureStorage();

Json change(int seq, {int changed = now, String delivery = 'received'}) => {
  'seq': seq,
  'changedAt': changed,
  'event': {
    ...question,
    'eventId': 'q$seq',
    'delivery': delivery,
    'text': 'notification $seq',
  },
};
Json page(int cursor, List<Json> entries, {bool more = false}) => {
  'entries': entries,
  'cursor': cursor,
  'more': more,
  'nextBefore': null,
};

DeviceCache cache({int days = 30, String id = 'test'}) => DeviceCache(
  secure,
  id,
  days: days,
  now: () => DateTime.fromMillisecondsSinceEpoch(now * 1000),
);

class SyncNode extends FakeNode {
  int head = 1;
  String scope = 'abc';
  final requests = <Json>[];
  @override
  Future<Json> call(String method, [Json params = const {}]) async {
    if (method == Wire.messageSync) {
      requests.add(params);
      if (params['peer'] != peer) return page(head, []);
      final after = params['after'];
      if (after == null) return page(head, [change(1)]);
      if (after == 1) return page(2, [change(2)], more: true);
      return page(head, [change(1, delivery: 'rejected')]);
    }
    final result = await super.call(method, params);
    if ([Wire.eventsSubscribe, Wire.syncSnapshot].contains(method)) {
      result['sync'] = {'revision': head, 'scope': scope};
      result['threads'] = true;
    }
    return result;
  }
}

NodeSession session(SyncNode fake, DeviceCache local) {
  final s = NodeSession(
    Device(Endpoint(ticket()), 'cert', 'key', 'route', pending: false),
    cache: local,
    connect: (_) async => fake,
  );
  addTearDown(s.dispose);
  return s;
}

void main() {
  setUp(() => FlutterSecureStorage.setMockInitialValues({}));

  test(
    'cached timeline opens offline, skips unchanged rows and merges in original order',
    () async {
      final first = SyncNode();
      final original = session(first, cache());
      await original.start();
      expect(first.requests, hasLength(2));
      await original.refresh();
      await original.readThread(peer, 'th1');
      expect(first.requests, hasLength(2));
      expect(first.reads, isEmpty);
      final second = SyncNode();
      final restored = session(second, cache());
      await restored.restore(await secure.readAll());
      expect(restored.online, isFalse);
      expect(restored.history[peer]!.events.single['eventId'], 'q1');
      expect(restored.canSend, isFalse);
      await restored.start();
      expect(second.requests, isEmpty);
      second.head = 3;
      await restored.refresh();
      expect(
        second.requests.where((p) => p['peer'] == peer).map((p) => p['after']),
        [1, 2],
      );
      final events = restored.history[peer]!.events;
      expect(events.map((e) => e['eventId']), ['q1', 'q2']);
      expect(events.first['delivery'], 'rejected');
      second.scope = 'new-scope';
      await restored.refresh();
      expect(restored.history[peer]!.events, hasLength(1));
      expect(second.requests.last.containsKey('after'), false);
    },
  );

  test(
    'retention uses server change time, not a fresh read or app restart',
    () async {
      final a = cache();
      final chat = a.chats[(actor, peer)] = CachedChat(actor, peer, 'a');
      await a.merge(
        chat,
        page(2, [change(1, changed: now - 10 * 86400), change(2)]),
      );
      await a.mark(actor, peer, [question]);
      final b = cache(days: 7);
      await b.restore(await secure.readAll());
      expect(b.chats[(actor, peer)]!.entries.keys, [2]);
      expect(b.chats[(actor, peer)]!.cursor, 2);
      expect(b.seen(actor, peer, question), true);
      expect(b.seen('east/bot', peer, question), false);
      expect(b.seen(actor, peer, {...question, 'delivery': 'expired'}), false);
      final other = cache(id: 'different');
      await other.restore(await secure.readAll());
      expect(other.chats, isEmpty);
      expect(other.seen(actor, peer, question), false);
      await b.clear();
      expect((await secure.readAll()).keys, ['link.seen.test']);
      await b.clear(forget: true);
      expect(await secure.readAll(), isEmpty);
    },
  );

  test(
    'retention disabled never persists messages and replays upserts once',
    () async {
      final local = cache(days: 0);
      final chat = local.chats[(actor, peer)] = CachedChat(actor, peer, 'abc');
      await local.merge(chat, page(1, [change(1)]));
      await local.merge(chat, page(1, [change(1)]));
      expect(chat.entries, hasLength(1));
      expect(await secure.readAll(), isEmpty);
    },
  );

  test('development progress is encrypted, incremental and bounded', () async {
    final local = cache();
    await local.mergeDevelopment('share-1', {
      'state': 'running',
      'messages': [
        {'role': 'user', 'text': '开始'},
        {'role': 'tool', 'text': '运行测试'},
      ],
    });
    await local.mergeDevelopment('share-1', {
      'state': 'idle',
      'messages': [
        {'role': 'tool', 'text': '运行测试'},
        {'role': 'assistant', 'text': '完成'},
      ],
    });
    expect(
      (local.development('share-1')!['messages'] as List).map((e) => e['text']),
      ['开始', '运行测试', '完成'],
    );
    final restored = cache();
    await restored.restore(await secure.readAll());
    expect(restored.development('share-1')!['state'], 'idle');
    expect((restored.development('share-1')!['messages'] as List).length, 3);
    final disabled = cache(days: 0);
    await disabled.mergeDevelopment('share-2', {
      'state': 'idle',
      'messages': [
        {'role': 'assistant', 'text': '不落盘'},
      ],
    });
    expect(
      (await secure.readAll()).values.any((value) => value.contains('不落盘')),
      isFalse,
    );
  });

  test('development cache ignores a stale native prefix', () async {
    final local = cache();
    await local.mergeDevelopment('share-1', {
      'state': 'running',
      'messages': [
        {'role': 'user', 'text': '开始'},
        {'role': 'assistant', 'text': '已收到，正在继续'},
        {'role': 'tool', 'text': '正在执行'},
      ],
    });
    await local.mergeDevelopment('share-1', {
      'state': 'running',
      'messages': [
        {'role': 'user', 'text': '开始'},
        {'role': 'assistant', 'text': '已收到'},
      ],
    });
    expect(
      (local.development('share-1')!['messages'] as List).map((e) => e['text']),
      ['开始', '已收到，正在继续', '正在执行'],
    );
  });

  test('development cache keeps one native row per request id', () async {
    final local = cache();
    await local.mergeDevelopment('share-1', {
      'state': 'running',
      'messages': [
        {
          'role': 'user',
          'text': '同一条指令',
          'clientRequestId': 'dev-1',
          'origin': 'app',
        },
        {
          'role': 'user',
          'text': '同一条指令',
          'clientRequestId': 'dev-1',
          'origin': 'native',
        },
      ],
    });
    final rows = local.development('share-1')!['messages'] as List;
    expect(rows, hasLength(1));
    expect(rows.single['clientRequestId'], 'dev-1');
  });

  test(
    'development cache never drops assistant rows from a short snapshot',
    () async {
      final local = cache();
      await local.mergeDevelopment('share-1', {
        'state': 'running',
        'messages': [
          {'role': 'user', 'text': '输入', 'entryId': 'u1'},
          {'role': 'assistant', 'text': '完整结果', 'entryId': 'a1'},
        ],
      });
      await local.mergeDevelopment('share-1', {
        'state': 'running',
        'messages': [
          {'role': 'user', 'text': '输入', 'entryId': 'u1'},
          {'role': 'tool', 'text': '运行命令', 'entryId': 't1'},
        ],
      });
      final rows = local.development('share-1')!['messages'] as List;
      expect(rows.map((e) => e['entryId']), ['u1', 'a1', 't1']);
    },
  );

  test(
    'read leaves open questions pending until dismissal or resolution',
    () async {
      final s = session(SyncNode(), cache());
      await s.start();
      s.admin = {
        'pairing': <String, dynamic>{'status': 'confirm'},
      };
      final inbox = Inbox([s]);
      expect(inbox.pending, 2);
      inbox.markAll();
      expect(Inbox([s]).pending, 2);
      s.markRead(peer, s.history[peer]!.events, dismiss: true);
      expect(Inbox([s]).pending, 1);
      s.admin = {
        'pairing': <String, dynamic>{'status': 'paired'},
      };
      expect(Inbox([s]).pending, 0);
      final known = s.history[peer]!.events.single;
      s.history[peer] = History([
        known,
        {...known, 'eventId': 'q2'},
        {
          ...known,
          'eventId': 'r2',
          'replyTo': 'q2',
          'sender': s.address,
          'kind': 'message',
          'work': {
            'id': 'r2',
            'type': 'message',
            'state': 'received',
            'threadId': 'th1',
            'taskId': null,
          },
        },
        {
          ...known,
          'eventId': 't1',
          'kind': 'request_task',
          'work': {
            'id': 't1',
            'type': 'task',
            'state': 'completed',
            'threadId': 'th1',
            'taskId': 'case1',
          },
        },
      ], null);
      expect(Inbox([s]).pending, 0);
      expect(Inbox([s]).unread, isEmpty);
    },
  );

  test(
    'read activity remains available as a recent conversation entry',
    () async {
      final s = session(SyncNode(), cache());
      await s.start();
      final first = Inbox([s]);
      expect(first.attention, hasLength(1));
      expect(first.newCount, 1);
      first.markAll();
      final afterRead = Inbox([s]);
      expect(afterRead.attention, hasLength(1));
      expect(afterRead.unread, isEmpty);
      expect(afterRead.newCount, 0);
      expect(afterRead.recent, hasLength(1));
      expect(afterRead.recent.single.$3['eventId'], 'q1');
    },
  );

  test(
    'the inbox shows at most one preview per topic, including alerts',
    () async {
      final s = session(SyncNode(), cache());
      await s.start();
      final question = s.history[peer]!.events.single;
      s.history[peer] = History([
        question,
        {
          ...question,
          'eventId': 'newer',
          'kind': 'blocked',
          'work': {
            'id': 'newer',
            'type': 'error',
            'state': 'waiting_input',
            'threadId': 'th1',
            'taskId': 'case1',
          },
        },
        {
          ...question,
          'eventId': 'last',
          'kind': 'message',
          'work': {
            'id': 'last',
            'type': 'message',
            'state': 'received',
            'threadId': 'th1',
            'taskId': null,
          },
        },
        {
          ...question,
          'eventId': 'other',
          'threadId': 'other',
          'kind': 'message',
          'work': {
            'id': 'other',
            'type': 'message',
            'state': 'received',
            'threadId': 'other',
            'taskId': null,
          },
        },
      ], null);
      final inbox = Inbox([s]);
      expect(inbox.attention.single.$3['eventId'], 'newer');
      expect(inbox.unread.single.$3['eventId'], 'other');
    },
  );
}
