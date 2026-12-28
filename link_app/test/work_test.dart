import 'package:flutter_test/flutter_test.dart';
import 'package:link_app/work.dart';

void main() {
  test('App reads the canonical Work projection', () {
    final event = <String, dynamic>{
      'eventId': 'e1',
      'work': {
        'id': 'e1',
        'type': 'task',
        'state': 'waiting_approval',
        'threadId': 't1',
        'taskId': 'task-1',
      },
    };
    expect(workTypeOf(event), 'task');
    expect(workStateOf(event), 'waiting_approval');
    expect(workTaskId(event), 'task-1');
    expect(workWaiting(event), isTrue);
    expect(workTerminal(event), isFalse);
  });

  test('events without Work are rejected', () {
    expect(() => workOf(<String, dynamic>{'eventId': 'e1'}), throwsStateError);
  });
}
