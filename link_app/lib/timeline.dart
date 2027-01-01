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
    if (a['role'] != b['role']) return false;
    final x = requestId(a), y = requestId(b);
    if (x != null && y != null && x != y) return false;
    final left = entryId(a), right = entryId(b);
    if (left != null && right != null) return left == right;
    if (x != null && y != null) return true;
    return a['kind'] == b['kind'] && a['text'] == b['text'];
  }

  static List<Json> deduplicateMessages(List<Json> messages) {
    final result = <Json>[];
    final positions = <String, int>{};
    for (final row in messages) {
      final id = row['role'] == 'user' ? requestId(row) : null;
      if (id != null && positions.containsKey(id)) {
        result[positions[id]!] = row;
      } else {
        if (id != null) positions[id] = result.length;
        result.add(row);
      }
    }
    return result;
  }

  // Ordered matches consume one row each. Two identical turns stay separate.
  static List<Json> merge(
    List<Json> old,
    List<Json> incoming, {
    int limit = 120,
  }) {
    final result = <Json>[];
    var start = 0, incomingStart = 0;
    for (var i = 0; i < incoming.length; i++) {
      final row = incoming[i];
      var index = old.indexWhere((item) => same(item, row), start);
      // Keep a longer cached answer if an unkeyed read only has its prefix.
      final partial =
          index < 0 &&
          start < old.length &&
          row['role'] == 'assistant' &&
          old[start]['role'] == 'assistant' &&
          entryId(row) == null &&
          entryId(old[start]) == null &&
          requestId(row) == null &&
          requestId(old[start]) == null &&
          messageText(row) != null &&
          (messageText(old[start])?.startsWith(messageText(row)!) ?? false);
      if (partial) index = start;
      if (index < 0) continue;
      // A matching answer can have newly visible steers before it.
      result.addAll(old.getRange(start, index));
      result.addAll(incoming.getRange(incomingStart, i));
      result.add(partial ? old[index] : row);
      start = index + 1;
      incomingStart = i + 1;
    }
    result.addAll(old.skip(start));
    result.addAll(incoming.skip(incomingStart));
    return result.length <= limit
        ? result
        : result.sublist(result.length - limit);
  }

  static List<Json> markLocal(
    List<Json> messages,
    List<Json> pending,
    List<Json> entries,
  ) {
    final remaining = [...pending];
    final previous = entries.where((m) => m['role'] == 'user').toList();
    return messages.map((row) {
      if (row['role'] != 'user') return row;
      final prior = previous.indexWhere((m) => same(m, row));
      if (prior >= 0) {
        final old = previous.removeAt(prior);
        if (old['origin'] == 'app') {
          return {
            ...row,
            'origin': 'app',
            'clientRequestId': ?requestId(row) ?? requestId(old),
          };
        }
        return row;
      }
      final id = requestId(row);
      // Only a newly observed user row without a native request id may
      // acknowledge an outstanding local prompt by its text.
      final index = remaining.indexWhere(
        (p) => id != null
            ? requestId(p) == id
            : messageText(row) != null && messageText(row) == messageText(p),
      );
      if (index < 0) return row;
      final item = remaining.removeAt(index);
      return {...row, 'origin': 'app', 'clientRequestId': ?requestId(item)};
    }).toList();
  }

  static List<Json> withoutConfirmedQueue(
    List<Json> current,
    List<Json> messages, {
    List<Json> previous = const [],
  }) {
    final confirmed = messages.where((row) => row['role'] == 'user').toList();
    final ids = confirmed.map(requestId).whereType<String>().toSet();
    for (final old in previous) {
      final i = confirmed.indexWhere((row) => same(row, old));
      if (i >= 0) confirmed.removeAt(i);
    }
    return current.where((item) {
      final id = requestId(item);
      if (id != null && ids.contains(id)) return false;
      final i = confirmed.indexWhere(
        (row) =>
            id == null &&
            requestId(row) == null &&
            messageText(row) != null &&
            messageText(row) == messageText(item),
      );
      if (i < 0) return true;
      confirmed.removeAt(i);
      return false;
    }).toList();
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
