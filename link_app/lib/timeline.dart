import 'identity.dart';

/// Small, provider-neutral operations for merging the native timeline with
/// optimistic App rows and the server queue.
///
/// The Node remains authoritative. These helpers only reconcile snapshots that
/// can overlap while a request is being acknowledged.
abstract final class TimelineMerge {
  static String? requestId(Json entry) {
    final value = entry['clientRequestId'];
    return value is String && value.isNotEmpty ? value : null;
  }

  static String? messageText(Json entry) {
    final value = entry['text'];
    return value is String && value.trim().isNotEmpty ? value : null;
  }

  static String? entryId(Json entry) {
    final value = entry['entryId'];
    return value is String && value.isNotEmpty ? value : null;
  }

  static bool same(Json a, Json b) {
    final left = entryId(a);
    final right = entryId(b);
    if (left != null && right != null) return left == right;
    final requestA = requestId(a);
    final requestB = requestId(b);
    if (requestA != null && requestB != null) {
      return requestA == requestB && a['role'] == b['role'];
    }
    return a['role'] == b['role'] &&
        a['kind'] == b['kind'] &&
        a['text'] == b['text'];
  }

  static bool _sameContent(Json a, Json b) =>
      a['role'] == b['role'] &&
      a['text'] is String &&
      b['text'] is String &&
      (a['text'] as String).startsWith(b['text'] as String);

  static List<Json> deduplicateMessages(List<Json> messages) {
    final result = <Json>[];
    for (final message in messages) {
      final id = requestId(message);
      if (message['role'] != 'user') {
        result.add(message);
        continue;
      }
      final index = result.indexWhere(
        (item) =>
            item['role'] == 'user' &&
            ((id != null && requestId(item) == id) ||
                (item['origin'] != message['origin'] &&
                    messageText(item) == messageText(message))),
      );
      if (index < 0) {
        result.add(message);
      } else {
        // The native row is authoritative once it has the same request id or
        // text. Preserve its latest delivery and origin fields.
        result[index] = message;
      }
    }
    return result;
  }

  static List<Json> merge(
    List<Json> old,
    List<Json> incoming, {
    int limit = 120,
  }) {
    if (old.isEmpty) return incoming.toList();
    if (incoming.isEmpty) return old.toList();
    final result = <Json>[...old];
    for (final item in incoming) {
      final index = result.indexWhere(
        (row) => same(row, item) || _sameContent(row, item),
      );
      if (index >= 0) {
        final current = result[index];
        if (entryId(current) != null ||
            entryId(item) != null ||
            !_sameContent(current, item)) {
          result[index] = item;
        }
      } else {
        result.add(item);
      }
    }
    while (result.length > limit) {
      result.removeAt(0);
    }
    return result;
  }

  static List<Json> withoutConfirmed(List<Json> current, List<Json> messages) {
    final currentIds = {
      for (final item in current)
        if (requestId(item) case final id) id,
    };
    final confirmed = {
      for (final message in messages)
        if (requestId(message) case final id when currentIds.contains(id)) id,
    };
    final confirmedText = <String, int>{};
    for (final message in messages) {
      final id = requestId(message);
      if (id != null && currentIds.contains(id)) continue;
      final text = messageText(message);
      if (text != null) confirmedText[text] = (confirmedText[text] ?? 0) + 1;
    }
    return current.where((item) {
      final id = requestId(item);
      if (id != null && confirmed.contains(id)) return false;
      final text = messageText(item);
      if (text != null && (confirmedText[text] ?? 0) > 0) {
        confirmedText[text] = confirmedText[text]! - 1;
        return false;
      }
      return true;
    }).toList();
  }

  static List<Json> markLocal(
    List<Json> messages,
    List<Json> pending,
    List<Json> entries,
  ) {
    final local = <String, Json>{};
    for (final item in pending) {
      final id = requestId(item);
      if (id != null) local[id] = item;
    }
    for (final item in entries.where((item) => item['origin'] == 'app')) {
      final id = requestId(item);
      if (id != null) local[id] = item;
    }
    final pendingByText = <String, List<Json>>{};
    for (final item in pending) {
      final text = messageText(item);
      if (text != null) pendingByText.putIfAbsent(text, () => []).add(item);
    }
    final result = <Json>[];
    for (final message in messages) {
      final id = requestId(message);
      if (id != null && local.containsKey(id)) {
        result.add({...message, 'origin': 'app'});
        continue;
      }
      final text = messageText(message);
      final candidates = text == null ? null : pendingByText[text];
      if (candidates != null && candidates.isNotEmpty) {
        final item = candidates.removeAt(0);
        result.add({
          ...message,
          'clientRequestId': ?requestId(item),
          'origin': 'app',
        });
        continue;
      }
      result.add(message);
    }
    return result;
  }

  static List<Json> withoutConfirmedQueue(
    List<Json> current,
    List<Json> messages,
  ) {
    final messageIds = {
      for (final message in messages)
        if (requestId(message) case final id) id,
    };
    final messageTexts = <String, int>{};
    for (final message in messages) {
      final text = messageText(message);
      if (text != null) messageTexts[text] = (messageTexts[text] ?? 0) + 1;
    }
    final result = <Json>[];
    for (final item in current) {
      final id = requestId(item);
      if (id != null && messageIds.contains(id)) continue;
      final text = messageText(item);
      if (text != null && (messageTexts[text] ?? 0) > 0) {
        messageTexts[text] = messageTexts[text]! - 1;
        continue;
      }
      result.add(item);
    }
    return result;
  }

  static bool sameEntries(List<Json> a, List<Json> b) {
    if (identical(a, b)) return true;
    if (a.length != b.length) return false;
    for (var i = 0; i < a.length; i++) {
      if (a[i]['entryId'] != b[i]['entryId'] ||
          a[i]['role'] != b[i]['role'] ||
          a[i]['text'] != b[i]['text'] ||
          a[i]['clientRequestId'] != b[i]['clientRequestId'] ||
          a[i]['origin'] != b[i]['origin'] ||
          a[i]['delivery'] != b[i]['delivery'] ||
          a[i]['kind'] != b[i]['kind'] ||
          a[i]['changes'] != b[i]['changes']) {
        return false;
      }
    }
    return true;
  }

  static bool sameQueue(List<Json> a, List<Json> b) {
    if (a.length != b.length) return false;
    for (var i = 0; i < a.length; i++) {
      if (a[i]['text'] != b[i]['text'] ||
          a[i]['clientRequestId'] != b[i]['clientRequestId']) {
        return false;
      }
    }
    return true;
  }

  static bool samePending(List<Json> a, List<Json> b) {
    if (a.length != b.length) return false;
    for (var i = 0; i < a.length; i++) {
      if (a[i]['text'] != b[i]['text'] ||
          a[i]['clientRequestId'] != b[i]['clientRequestId'] ||
          a[i]['delivery'] != b[i]['delivery']) {
        return false;
      }
    }
    return true;
  }
}
