import 'cache.dart';
import 'identity.dart';
import 'session.dart';

typedef Activity = (NodeSession, String, Json);

/// Notifications are local to the phone. Pairing decisions always belong to Node.
class Inbox {
  Inbox(Iterable<NodeSession> sessions) {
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
                !failedDeliveries.contains(e['delivery']) &&
                (e['sender'] == s.address ||
                    const ['result', 'canceled'].contains(e['kind'])))
              e['replyTo'],
        };
        final latest = <String, Activity>{};
        final important = <String, Activity>{};
        for (final e in events) {
          final failed = failedDeliveries.contains(e['delivery']);
          if (!failed &&
              (e['sender'] == s.address ||
                  const ['started', 'canceled'].contains(e['kind']) ||
                  resolved.contains(e['eventId']))) {
            continue;
          }
          if (e['kind'] == 'request_task' &&
              !failed &&
              const [
                'completed',
                'canceled',
                'expired',
              ].contains(e['task']?['status'])) {
            continue;
          }
          if (s.seen(entry.key, e)) continue;
          final item = (s, entry.key, e);
          final String id = entry.key.startsWith('#') || !s.supportsThreads
              ? entry.key
              : e['threadId'];
          if (failed || e['kind'] == 'question' || e['kind'] == 'blocked') {
            important[id] = item;
          } else {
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
  }
  final approvals = <NodeSession>[];
  final requests = <(NodeSession, Json)>[];
  final collaborations = <(NodeSession, Json)>[];
  final attention = <Activity>[], unread = <Activity>[];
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
