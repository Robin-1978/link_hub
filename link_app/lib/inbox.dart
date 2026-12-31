import 'identity.dart';
import 'session.dart';
import 'work.dart';

typedef Activity = (NodeSession, String, Json);

/// Notifications are local to the phone. Pairing decisions always belong to Node.
class Inbox {
  Inbox(Iterable<NodeSession> sessions) {
    final recentByThread = <String, Activity>{};
    for (final s in sessions) {
      if (s.canSend) {
        for (final route in s.collaborations) {
          if (route['approved'] == false) collaborations.add((s, route));
        }
        for (final project in s.projects) {
          if (project['pending'] != null) requests.add((s, project));
        }
      }
      if (s.online && s.pairing['status'] == 'confirm') approvals.add(s);
      for (final entry in s.history.entries) {
        final events = entry.value.events;
        final resolved = {
          for (final e in events)
            if (e['replyTo'] != null &&
                !workFailed(e) &&
                (e['sender'] == s.address ||
                    const ['result', 'cancelled'].contains(workTypeOf(e))))
              e['replyTo'],
        };
        final latest = <String, Activity>{};
        final important = <String, Activity>{};
        for (final e in events) {
          final type = workTypeOf(e);
          final failed = workFailed(e);
          final work = workOf(e);
          if (!failed &&
              (e['sender'] == s.address ||
                  const ['progress', 'cancelled'].contains(type) ||
                  resolved.contains(e['eventId']))) {
            continue;
          }
          if (type == 'task' && !failed && workTerminal(e)) {
            continue;
          }
          if (type == 'input_required' && resolved.contains(e['replyTo'])) {
            continue;
          }
          final item = (s, entry.key, e);
          final String id = entry.key.startsWith('#') || !s.supportsThreads
              ? entry.key
              : work['threadId'];
          final recentKey = '${s.nodeKey}|${s.address}|${entry.key}|$id';
          final previous = recentByThread[recentKey];
          if (previous == null ||
              (e['createdAt'] as int) > (previous.$3['createdAt'] as int)) {
            recentByThread[recentKey] = item;
          }
          final seen = s.seen(entry.key, e);
          if (!seen) newCount++;
          final needsAnswer = type == 'input_required' || workWaiting(e);
          if (s.cache?.dismissed(s.address, entry.key, e) == true) continue;
          if (needsAnswer || (!seen && (failed || type == 'error'))) {
            important[id] = item;
          } else if (!seen) {
            latest[id] = item;
          }
        }
        latest.removeWhere((id, _) => important.containsKey(id));
        attention.addAll(important.values);
        unread.addAll(latest.values);
      }
    }
    for (final list in [attention, unread]) {
      list.sort(
        (a, b) => (b.$3['createdAt'] as int).compareTo(a.$3['createdAt']),
      );
    }
    final sortedRecent = recentByThread.values.toList()
      ..sort((a, b) => (b.$3['createdAt'] as int).compareTo(a.$3['createdAt']));
    recent.addAll(sortedRecent);
  }
  final approvals = <NodeSession>[];
  final requests = <(NodeSession, Json)>[];
  final collaborations = <(NodeSession, Json)>[];
  final attention = <Activity>[], unread = <Activity>[];
  int newCount = 0;

  /// Keep a stable Workbench entry after an event has been marked read.
  final recent = <Activity>[];
  int get pending =>
      approvals.length +
      requests.length +
      collaborations.length +
      attention.length;
  void markAll() {
    final targets = {
      for (final (s, peer, _) in [...attention, ...unread]) (s, peer),
    };
    for (final (session, peer) in targets) {
      session.markRead(peer, session.history[peer]!.events);
    }
  }
}
