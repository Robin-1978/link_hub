import 'dart:async';

import 'identity.dart';

typedef ProjectPageReader = Future<Json> Function(String share);

/// Coalesces project reads and discards a page that was invalidated while it
/// was in flight. Transport and UI layers do not need to know this protocol.
class ProjectCoordinator {
  ProjectCoordinator(this._read);
  final ProjectPageReader _read;
  final _snapshots = <String, Json>{};
  final _reads = <String, Future<Json>>{};
  final _dirty = <String>{};
  int _epoch = 0;

  Json? snapshot(String share) => _snapshots[share];

  void invalidate(String share) {
    _epoch++;
    _dirty.add(share);
  }

  void invalidateAll() {
    _epoch++;
    _dirty.addAll(_snapshots.keys);
  }

  Future<Json> read(String share, {bool force = true, bool hard = false}) {
    final pending = _reads[share];
    if (pending != null && !hard) return pending;
    if (hard && pending != null) {
      _epoch++;
      _reads.remove(share);
    }
    if (!force && !_dirty.contains(share)) {
      final cached = _snapshots[share];
      if (cached != null) return Future<Json>.value(cached);
    }
    late final Future<Json> future;
    future = () async {
      for (var attempt = 0; attempt < 2; attempt++) {
        final epoch = _epoch;
        final page = await _read(share);
        // A clear leaves no replacement read, so the old request must retry
        // against the new epoch. A hard read installs a replacement future,
        // so this older result must not overwrite the fresh snapshot.
        if (!identical(_reads[share], future) && _reads[share] != null) {
          return page;
        }
        if (epoch == _epoch || attempt == 1) {
          _snapshots[share] = page;
          _dirty.remove(share);
          return page;
        }
      }
      throw StateError('project read did not settle');
    }();
    _reads[share] = future;
    unawaited(
      future.then<void>(
        (_) {
          if (identical(_reads[share], future)) _reads.remove(share);
        },
        onError: (Object _, StackTrace stack) {
          if (identical(_reads[share], future)) _reads.remove(share);
        },
      ),
    );
    return future;
  }

  void clear() {
    _epoch++;
    _reads.clear();
    _snapshots.clear();
    _dirty.clear();
  }
}
