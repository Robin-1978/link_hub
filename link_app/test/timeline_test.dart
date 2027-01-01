import 'package:flutter_test/flutter_test.dart';
import 'package:link_app/timeline.dart';

void main() {
  test('native echo replaces one optimistic App row', () {
    final merged = TimelineMerge.deduplicateMessages([
      {
        'role': 'user',
        'text': '运行测试',
        'clientRequestId': 'request-1',
        'origin': 'app',
        'delivery': 'accepted',
      },
      {
        'role': 'user',
        'text': '运行测试',
        'clientRequestId': 'request-1',
        'origin': 'native',
      },
    ]);

    expect(merged, hasLength(1));
    expect(merged.single['origin'], 'native');
    expect(merged.single['delivery'], isNull);
  });

  test('a transient snapshot cannot erase the durable final answer', () {
    final old = [
      {'role': 'user', 'text': '继续'},
      {
        'role': 'assistant',
        'text': '已经完成',
        'entryId': 'answer-1',
        'phase': 'final',
      },
    ];
    final fetched = [
      {'role': 'user', 'text': '继续'},
    ];

    final result = TimelineMerge.merge(old, fetched);

    expect(result, hasLength(2));
    expect(result.last['text'], '已经完成');
  });

  test(
    'a steer restored from Codex history stays before the cached answer',
    () {
      final first = {'role': 'user', 'text': '开始', 'entryId': 'u1'};
      final answer = {'role': 'assistant', 'text': '完成', 'entryId': 'a1'};
      final later = {'role': 'user', 'text': '下一轮', 'entryId': 'u2'};
      final snapshot = [
        first,
        {'role': 'user', 'text': '继续', 'clientRequestId': 's1'},
        {'role': 'user', 'text': '继续', 'clientRequestId': 's2'},
        answer,
        later,
      ];
      final merged = TimelineMerge.merge([first, answer, later], snapshot);
      expect(merged, snapshot);
      expect(TimelineMerge.merge(merged, snapshot), snapshot);
    },
  );

  test('queue rows disappear once the native transcript confirms them', () {
    final queue = [
      {'text': '先跑测试', 'clientRequestId': 'request-1'},
      {'text': '再看日志', 'clientRequestId': 'request-2'},
    ];
    final messages = [
      {'role': 'user', 'text': '先跑测试', 'clientRequestId': 'request-1'},
    ];

    final result = TimelineMerge.withoutConfirmedQueue(queue, messages);

    expect(result, hasLength(1));
    expect(result.single['clientRequestId'], 'request-2');
  });

  test('same text removes only one duplicate queue row', () {
    final result = TimelineMerge.withoutConfirmedQueue(
      [
        {'text': '重复输入'},
        {'text': '重复输入'},
      ],
      [
        {'role': 'user', 'text': '重复输入'},
      ],
    );

    expect(result, hasLength(1));
  });
}
