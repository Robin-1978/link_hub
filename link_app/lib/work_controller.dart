import 'dart:async';
import 'dart:io';
import 'dart:math' show max;

import 'package:flutter/foundation.dart';

import 'identity.dart';
import 'session.dart';
import 'timeline.dart';

enum WorkReceipt { submitted, stoppedContinued, stopped, idle }

/// Owns one native development session's projection and request coordination.
/// The page renders this object and keeps only visual preferences locally.
class WorkController extends ChangeNotifier {
  WorkController(this.node, this.share, this.provider) {
    node.addListener(_changed);
    _restoreCache();
  }

  final NodeSession node;
  final String share;
  final String provider;

  String state = 'loading';
  Set<String> controls = const {};
  bool get canSubmit =>
      available &&
      !manualRefreshing &&
      !attaching &&
      !interrupting &&
      (state == 'idle' ||
          state == 'failed' ||
          (controls.contains('steer') &&
              (state == 'running' || state == 'waiting'))) &&
      (!sending || controls.contains('steer'));

  int queued = 0;
  // Display the current device snapshot only. These are never submission jobs.
  int steerPending = 0;
  String? steerPreview;
  String? unavailableReason;
  WorkReceipt? receipt;
  Iterable<Json> get unconfirmed =>
      pending.where((row) => row['delivery'] == 'unknown');
  List<Json> entries = [];
  List<Json> liveEntries = [];
  List<Json> queue = [];
  List<Json> pending = [];
  List<Json> pendingAttachments = [];

  bool manualRefreshing = false;
  bool interrupting = false;
  bool attaching = false;
  double? attachmentProgress;

  bool foreground = true;
  int _sendCount = 0;
  bool get sending => _sendCount > 0;
  bool _reading = false;
  bool get reading => _reading;
  int _nodeRevision = -1;
  int _nodeChangeSignal = -1;
  Timer? _fallback;
  Future<bool>? _refreshFuture;
  bool _refreshAgain = false;
  bool _disposed = false;

  bool get visible => node.projects.any((s) => s['id'] == share);
  bool get known => visible || node.cachedDevelopment(share) != null;
  bool get available => known && node.canSend;

  void _restoreCache() {
    final cached = node.cachedDevelopment(share);
    if (cached == null) return;
    // Cached history can be read offline. Only a live snapshot can enable controls.
    state = node.online ? 'loading' : 'offline';
    unavailableReason = cached['reason'] as String?;
    entries = _cleanCodexHistory(
      (cached['messages'] as List? ?? const []).whereType<Json>().toList(),
    );
    pending = (cached['pending'] as List? ?? const [])
        .whereType<Json>()
        .toList();
  }

  Future<void> start() async {
    if (_disposed) return;
    await refresh();
  }

  void setForeground(bool value) {
    if (_disposed || foreground == value) return;
    foreground = value;
    _fallback?.cancel();
    _fallback = null;
    _notify();
    if (foreground) unawaited(refresh());
  }

  void _changed() {
    if (_disposed) return;
    final beforeKnown = known;
    final beforeOnline = node.online;
    final beforeState = state;
    final beforePrompt = prompt?['id'];
    if (node.pendingPrompt(share) != prompt?['id']) prompt = null;
    final changed = node.revision != _nodeRevision;
    if (changed) _nodeRevision = node.revision;
    final signaled = node.changeSignal != _nodeChangeSignal;
    if (signaled) _nodeChangeSignal = node.changeSignal;

    if (!known || !node.online) {
      _fallback?.cancel();
      _fallback = null;
      prompt = null;
      _offline();
    } else if ((state == 'offline' && _refreshFuture == null) ||
        (prompt == null && node.pendingPrompt(share) != null)) {
      unawaited(refresh());
    } else if (changed || signaled) {
      if (_reading || sending) {
        _refreshAgain = true;
      } else {
        unawaited(refresh(hard: true));
      }
    }

    if (beforeKnown != known ||
        beforeOnline != node.online ||
        beforeState != state ||
        beforePrompt != prompt?['id'] ||
        changed ||
        signaled) {
      _notify();
    }
  }

  void _offline() {
    state = 'offline';
    queue = [];
    queued = 0;
    steerPending = 0;
    steerPreview = null;
    controls = const {};
    receipt = null;
  }

  Json? prompt;

  List<Json> _cleanCodexHistory(List<Json> rows) {
    if (provider != 'codex') return rows;
    return rows.where((entry) {
      if (entry['role'] == 'user') return true;
      if (entry['role'] != 'assistant') return false;
      if (entry['phase'] == null) return true;
      return entry['phase'] == 'final' || entry['phase'] == 'final_answer';
    }).toList();
  }

  List<Json> displayTimeline() {
    return [...entries, ...liveEntries];
  }

  Future<bool> refresh({
    bool force = false,
    bool hard = false,
    bool replace = false,
  }) {
    if (_disposed || (!foreground && !force)) return Future<bool>.value(false);
    final current = _refreshFuture;
    if (current != null) {
      if (replace) {
        return current.then((_) => refresh(force: true, replace: true));
      }
      if (force || hard) _refreshAgain = true;
      return current;
    }
    late final Future<bool> future;
    future = _refreshImpl(force, hard: hard, replace: replace).whenComplete(() {
      if (!identical(_refreshFuture, future)) return;
      _refreshFuture = null;
      if (_refreshAgain && !_disposed) {
        _refreshAgain = false;
        unawaited(refresh(hard: true));
      }
    });
    _refreshFuture = future;
    return future;
  }

  Future<bool> _refreshImpl(
    bool force, {
    required bool hard,
    required bool replace,
  }) async {
    if (_disposed) return false;
    _fallback?.cancel();
    _fallback = null;
    _reading = true;
    if (force) {
      manualRefreshing = true;
      _notify();
    }
    try {
      if (force || !node.online || !known) await node.refresh();
      if (_disposed) return false;
      if (!node.online || !known) {
        _offline();
        return false;
      }
      final reply = await node.readProject(
        share,
        force: true,
        hard: force || hard,
      );
      if (_disposed || !known || !node.online) return false;
      final fetched = _cleanCodexHistory(
        TimelineMerge.deduplicateMessages(
          TimelineMerge.markLocal(
            (reply['messages'] as List).whereType<Json>().toList(),
            pending.where((p) => p['delivery'] != 'unknown').toList(),
            entries,
          ),
        ),
      );
      final fetchedLive = TimelineMerge.deduplicateMessages(
        (reply['live'] as List? ?? const []).whereType<Json>().toList(),
      );
      final previous = _cleanCodexHistory(
        TimelineMerge.deduplicateMessages(entries),
      );

      final nextState = reply['state'] as String? ?? 'offline';
      final nextControls = (reply['controls'] as List? ?? const [])
          .whereType<String>()
          .toSet();
      final nextReason = reply['reason'] as String?;
      // An unavailable or empty read cannot justify losing a working offline copy.
      final rebuild =
          replace &&
          fetched.isNotEmpty &&
          const {'running', 'waiting', 'idle', 'failed'}.contains(nextState);
      final next = rebuild ? fetched : TimelineMerge.merge(previous, fetched);
      final rawQueue = (reply['queue'] as List? ?? const [])
          .whereType<Json>()
          .toList();
      final nextQueue = TimelineMerge.withoutConfirmedQueue(
        rawQueue,
        fetched,
        previous: previous,
      );
      // Node caps the text preview at eight. Subtract only matched echoes
      // from the full count, keeping queue entries outside that window.
      final nextQueued =
          nextQueue.length +
          max<int>(
            0,
            (reply['queued'] as int? ?? rawQueue.length) - rawQueue.length,
          );
      final nextSteers = reply['steerPending'] as int? ?? 0;
      final nextPreview = nextSteers > 0
          ? reply['steerPreview'] as String?
          : null;
      final nextPrompt =
          (reply['prompt'] as Json?)?['id'] == node.pendingPrompt(share)
          ? reply['prompt'] as Json?
          : null;
      final confirmed = [
        ...fetched.where((m) => m['role'] == 'user'),
        ...rawQueue,
      ].map(TimelineMerge.requestId).whereType<String>().toSet();
      final nextPending = pending
          .where(
            (p) =>
                (p['delivery'] == 'sending' || p['delivery'] == 'unknown') &&
                !confirmed.contains(TimelineMerge.requestId(p)),
          )
          .toList();
      final changed =
          state != nextState ||
          !setEquals(controls, nextControls) ||
          unavailableReason != nextReason ||
          queued != nextQueued ||
          steerPending != nextSteers ||
          steerPreview != nextPreview ||
          !TimelineMerge.sameEntries(entries, next) ||
          !TimelineMerge.sameEntries(liveEntries, fetchedLive) ||
          prompt?['id'] != nextPrompt?['id'] ||
          !TimelineMerge.sameQueue(queue, nextQueue) ||
          !TimelineMerge.samePending(pending, nextPending);
      final finalChanged =
          next.isNotEmpty &&
          next.last['role'] == 'assistant' &&
          (entries.isEmpty || entries.last['text'] != next.last['text']);
      final liveProgress = nextState == 'running' && fetchedLive.isNotEmpty;
      final clearReceipt =
          receipt != null &&
          (liveProgress ||
              nextState == 'offline' ||
              pending.any(
                (p) =>
                    p['delivery'] != 'sending' &&
                    confirmed.contains(TimelineMerge.requestId(p)),
              ) ||
              (receipt == WorkReceipt.submitted &&
                  (nextState == 'idle' || nextState == 'failed')));
      if (rebuild) {
        // Replace the single stored page first. A write failure leaves both copies intact.
        try {
          await node.cacheDevelopment(share, {
            'state': nextState,
            'messages': next,
            'pending': nextPending,
          }, replace: true);
        } on Exception {
          return false;
        }
        if (_disposed || !known || !node.online) return false;
      }
      controls = nextControls;
      state = nextState;
      unavailableReason = nextReason;
      queued = nextQueued;
      steerPending = nextSteers;
      steerPreview = nextPreview;
      queue = nextQueue;
      pending = nextPending;
      prompt = nextPrompt;
      if (nextState != 'offline' && nextState != 'unknown') {
        entries = next;
        liveEntries = fetchedLive;
        if (finalChanged) receipt = null;
        if (clearReceipt) receipt = null;
      } else {
        liveEntries = const [];
      }
      _nodeRevision = node.revision;
      if (changed || finalChanged || clearReceipt) _notify();
      if (!replace && nextState != 'offline' && nextState != 'unknown') {
        _cacheCurrent();
      }
      return rebuild;
    } catch (error) {
      if (!_disposed) {
        _offline();
        unavailableReason = error is LinkError ? error.message : null;
        _notify();
      }
      return false;
    } finally {
      _reading = false;
      if (force) {
        manualRefreshing = false;
        _notify();
      }
      if (!_disposed && foreground && known && node.online && !sending) {
        final delay = state == 'running' || receipt != null
            ? const Duration(seconds: 15)
            : const Duration(seconds: 30);
        _fallback = Timer(delay, () => unawaited(refresh(hard: true)));
      }
    }
  }

  Future<void> submit(
    String text, {
    String? model,
    String? effort,
    List<Json>? attachments,
  }) async {
    if (!canSubmit || text.trim().isEmpty) return;
    final key = 'dev-${randomToken()}';
    final chooseSessionOptions =
        (state == 'idle' || state == 'failed') && !sending;
    pending = [
      ...pending,
      <String, dynamic>{
        'role': 'user',
        'text': text,
        'clientRequestId': key,
        'origin': 'app',
        'delivery': 'sending',
      },
    ];
    pendingAttachments = [];
    _sendCount++;
    _fallback?.cancel();
    _notify();
    _cacheCurrent();
    String? delivery;
    try {
      final result = await node.project(
        share,
        text: text,
        request: key,
        model: chooseSessionOptions && controls.contains('model')
            ? model
            : null,
        effort: chooseSessionOptions && controls.contains('effort')
            ? effort
            : null,
        attachments: attachments?.isEmpty == true ? null : attachments,
        allowCachedShare: true,
      );
      switch (result['state']) {
        case 'accepted':
        case 'steered':
        case 'queued':
          delivery = result['state'] as String;
          receipt = delivery == 'accepted' ? WorkReceipt.submitted : null;
          if (state == 'idle' || state == 'failed') state = 'running';
        case 'busy':
        case 'rejected':
        case 'offline':
          delivery = 'rejected';
          pendingAttachments = [...?attachments, ...pendingAttachments];
          if (result['state'] == 'busy') {
            throw const LinkError('当前会话仍在运行，草稿已保留');
          }
          if (result['state'] == 'rejected') {
            throw const LinkError('会话配置已变化，请重新选择模型或强度');
          }
          throw LinkError(result['reason'] as String? ?? '原生 Agent 暂时无法连接');
      }
    } on Exception {
      if (delivery == 'rejected') rethrow;
      // No receipt. Keep the text for review instead of risking a second send.
    } finally {
      pending = [
        for (final item in pending)
          if (TimelineMerge.requestId(item) != key)
            item
          else if (delivery != 'rejected')
            {...item, 'delivery': delivery ?? 'unknown'},
      ];
      _sendCount--;
      _cacheCurrent();
      _notify();
      await refresh(hard: true);
    }
  }

  Future<WorkReceipt?> interrupt({bool startQueued = false}) async {
    if (interrupting || !available || !controls.contains('interrupt')) {
      return null;
    }
    interrupting = true;
    _fallback?.cancel();
    _notify();
    try {
      final result = await node.interruptProject(
        share,
        allowCachedShare: true,
        startQueued: startQueued,
      );
      if (_disposed) return null;
      final resultState = result['state'];
      receipt = switch (resultState) {
        'continued' => WorkReceipt.stoppedContinued,
        'interrupted' => WorkReceipt.stopped,
        'idle' => WorkReceipt.idle,
        _ => null,
      };
      if (resultState == 'continued') state = 'running';
      _notify();
      await refresh(force: true);
      if (resultState == 'unknown') throw const LinkError('未能确认停止，请核对运行结果');
      return receipt;
    } finally {
      interrupting = false;
      _notify();
    }
  }

  Future<void> addAttachments(List<File> files, List<int> sizes) async {
    if (!available || attaching || files.isEmpty) return;
    final total = sizes.fold<int>(0, (sum, size) => sum + size);
    var completed = 0;
    attaching = true;
    attachmentProgress = total > 0 ? 0 : null;
    _notify();
    try {
      final uploaded = <Json>[];
      for (var i = 0; i < files.length; i++) {
        uploaded.add(
          await node.uploadAttachment(
            files[i],
            onProgress: (done, size) {
              if (_disposed || total <= 0) return;
              attachmentProgress = (completed + done) / total.clamp(1, 1 << 60);
              _notify();
            },
          ),
        );
        completed += sizes[i];
      }
      pendingAttachments = [...pendingAttachments, ...uploaded];
      _notify();
    } finally {
      attaching = false;
      attachmentProgress = null;
      _notify();
    }
  }

  void removeAttachment(Json attachment) {
    pendingAttachments = pendingAttachments
        .where((item) => item != attachment)
        .toList();
    _notify();
  }

  void dismissUnconfirmed(Json row) {
    pending = pending.where((item) => !identical(item, row)).toList();
    _cacheCurrent();
    _notify();
  }

  Json get _cachePage => {
    'state': state,
    'reason': ?unavailableReason,
    'messages': entries,
    'pending': pending,
  };

  void _cacheCurrent() {
    unawaited(node.cacheDevelopment(share, _cachePage));
  }

  void _notify() {
    if (!_disposed) notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    _fallback?.cancel();
    node.removeListener(_changed);
    super.dispose();
  }
}
