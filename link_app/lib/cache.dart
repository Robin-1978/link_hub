import 'dart:collection';
import 'dart:convert';

import 'package:crypto/crypto.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import 'identity.dart';

const retentionOptions = [7, 30, 90, 0];
const retentionKey = 'link.retention';
const failedDeliveries = {'rejected', 'expired', 'revoked', 'unknown'};

String _digest(Object fields) =>
    sha256.convert(utf8.encode(jsonEncode(fields))).toString();

/// A revision tracks change order, while seq keeps the original display order.
class CachedChat {
  CachedChat(this.actor, this.peer, this.scope);
  final String actor, peer, scope;
  final entries = SplayTreeMap<int, Json>();
  int? cursor, before;
  List<Json> get messages => [
    for (final row in entries.values)
      {...row['event'] as Json, '_seq': row['seq']},
  ];
  Json get metadata => {
    'actor': actor,
    'peer': peer,
    'scope': scope,
    'cursor': cursor,
    'before': before,
  };
}

/// Per-binding encrypted rows. The checkpoint is written after the rows so
/// replaying an interrupted batch is an upsert, never a skipped delivery.
class DeviceCache {
  DeviceCache(this.storage, this.id, {this.days = 30, DateTime Function()? now})
    : _now = now ?? DateTime.now;
  final FlutterSecureStorage storage;
  final String id;
  final DateTime Function() _now;
  int days;
  final chats = <(String, String), CachedChat>{};
  final _seen = <String>{};
  String get _prefix => 'link.cache.$id.';
  String get _seenKey => 'link.seen.$id';
  String _key(CachedChat chat) =>
      '$_prefix${_digest([chat.actor, chat.peer])}.';
  bool _removed = false;
  Future<void> _writes = Future.value();
  Future<void> _enqueue(Future<void> Function() fn) {
    final pending = _writes.then((_) => fn());
    _writes = pending.catchError((Object _) {});
    return pending;
  }

  String _readKey(String actor, String peer, Json e) => _digest([
    actor,
    peer,
    e['eventId'],
    if (failedDeliveries.contains(e['delivery'])) e['delivery'],
  ]);
  bool seen(String actor, String peer, Json e) =>
      _seen.contains(_readKey(actor, peer, e));
  Future<void>? mark(String actor, String peer, Iterable<Json> events) {
    if (_removed) return null;
    final previous = _seen.length;
    for (final e in events) {
      _seen.add(_readKey(actor, peer, e));
    }
    if (previous == _seen.length) return null;
    while (_seen.length > 2048) {
      _seen.remove(_seen.first);
    }
    return _enqueue(
      () => storage.write(key: _seenKey, value: jsonEncode(_seen.toList())),
    );
  }

  Future<void> restore(Map<String, String> records) async {
    try {
      final value = records[_seenKey];
      if (value != null) {
        _seen.addAll((jsonDecode(value) as List).cast<String>());
      }
      final keep = <String>{};
      for (final key in records.keys.where(
        (k) => k.startsWith(_prefix) && k.endsWith('.meta'),
      )) {
        final meta = jsonDecode(records[key]!) as Json;
        final chat = CachedChat(meta['actor'], meta['peer'], meta['scope'])
          ..before = meta['before']
          ..cursor = meta['cursor'];
        final prefix = _key(chat);
        if (key != '${prefix}meta' || days == 0) continue;
        chats[(chat.actor, chat.peer)] = chat;
        keep.add(key);
        final oldBefore = chat.before;
        for (final item in records.keys.where(
          (k) => k.startsWith(prefix) && k != key,
        )) {
          final row = jsonDecode(records[item]!) as Json;
          if (_expired(row)) {
            _advanceBefore(chat, row['seq']);
          } else {
            chat.entries[row['seq']] = row;
            keep.add(item);
          }
        }
        if (oldBefore != chat.before) {
          await storage.write(key: key, value: jsonEncode(chat.metadata));
        }
      }
      for (final key
          in records.keys
              .where((k) => k.startsWith(_prefix) && !keep.contains(k))
              .toList()) {
        await storage.delete(key: key);
      }
    } on FormatException {
      await clear();
    } on TypeError {
      await clear();
    }
  }

  bool _expired(Json row) =>
      (row['changedAt'] as int) <
      _now().subtract(Duration(days: days)).millisecondsSinceEpoch ~/ 1000;
  void _advanceBefore(CachedChat chat, int seq) {
    if ((chat.before ?? 0) <= seq) chat.before = seq + 1;
  }

  Future<void> merge(CachedChat chat, Json page) => _enqueue(() async {
    if (_removed || chats[(chat.actor, chat.peer)] != chat) return;
    final prefix = _key(chat);
    if (chat.cursor == null) chat.before = page['nextBefore'];
    for (final row in (page['entries'] as List).cast<Json>()) {
      final seq = row['seq'] as int;
      if (days > 0 && _expired(row)) {
        _advanceBefore(chat, seq);
        continue;
      }
      chat.entries[seq] = row;
      if (days > 0) {
        await storage.write(key: '$prefix$seq', value: jsonEncode(row));
      }
    }
    while (chat.entries.length > 100) {
      final seq = chat.entries.firstKey()!;
      chat.entries.remove(seq);
      _advanceBefore(chat, seq);
      if (days > 0) await storage.delete(key: '$prefix$seq');
    }
    if (days > 0) {
      await storage.write(
        key: '${prefix}meta',
        value: jsonEncode({...chat.metadata, 'cursor': page['cursor']}),
      );
    }
    chat.cursor = page['cursor'];
  });

  Future<void> prune(Map<String, String> scopes) => _enqueue(() async {
    for (final entry in chats.entries.toList()) {
      final chat = entry.value;
      if (scopes[chat.actor] == chat.scope) continue;
      chats.remove(entry.key);
      await _erase(chat);
    }
  });

  Future<void> _erase(CachedChat chat) async {
    final prefix = _key(chat);
    await storage.delete(key: '${prefix}meta');
    for (final seq in chat.entries.keys) {
      await storage.delete(key: '$prefix$seq');
    }
  }

  Future<void> reset(CachedChat chat) => _enqueue(() async {
    await _erase(chat);
    chat.entries.clear();
    chat.cursor = chat.before = null;
  });

  Future<void> trim() => _enqueue(() async {
    if (days == 0 || _removed) return;
    for (final chat in chats.values.toList()) {
      final expired = chat.entries.entries
          .where((e) => _expired(e.value))
          .toList();
      for (final row in expired) {
        await storage.delete(key: '${_key(chat)}${row.key}');
        _advanceBefore(chat, row.key);
        chat.entries.remove(row.key);
      }
      if (expired.isNotEmpty) {
        await storage.write(
          key: '${_key(chat)}meta',
          value: jsonEncode(chat.metadata),
        );
      }
    }
  });

  Future<void> clear({bool forget = false}) {
    if (forget) _removed = true;
    return _enqueue(() async {
      final records = await storage.readAll();
      for (final key
          in records.keys.where((k) => k.startsWith(_prefix)).toList()) {
        await storage.delete(key: key);
      }
      chats.clear();
      if (forget) await storage.delete(key: _seenKey);
    });
  }
}
