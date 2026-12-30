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
