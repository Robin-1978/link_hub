import 'identity.dart';

/// The canonical user-facing view of a Link event.
///
/// Current Nodes include this object in every event. UI code should use these
/// helpers instead of reading `kind` or `task.status` directly.
Json workOf(Json event) {
  final value = event['work'];
  if (value is! Json ||
      value['type'] is! String ||
      value['state'] is! String ||
      value['threadId'] is! String) {
    throw StateError('Link event is missing its Work projection');
  }
  return value;
}

String workTypeOf(Json event) => workOf(event)['type'] as String? ?? 'message';

String workStateOf(Json event) =>
    workOf(event)['state'] as String? ?? 'unknown';

String? workTaskId(Json event) {
  final value = workOf(event)['taskId'];
  if (value is String && value.isNotEmpty) return value;
  return null;
}

bool workFailed(Json event) =>
    const {'failed', 'unknown'}.contains(workStateOf(event));

bool workWaiting(Json event) =>
    const {'waiting_input', 'waiting_approval'}.contains(workStateOf(event));

bool workTerminal(Json event) =>
    const {'completed', 'failed', 'cancelled'}.contains(workStateOf(event));
