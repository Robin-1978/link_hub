import 'dart:async';
import 'dart:io';

import 'package:flutter/foundation.dart';

import 'identity.dart';
import 'session.dart';
import 'timeline.dart';

enum WorkReceipt { submitted, steered, queued, stoppedContinued, stopped, idle }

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
  int queued = 0;
  String? unavailableReason;
  WorkReceipt? receipt;
  String? uncertain;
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
  Future<void>? _refreshFuture;
  bool _refreshAgain = false;
  bool _disposed = false;

  bool get visible => node.projects.any((s) => s['id'] == share);
  bool get known => visible || node.cachedDevelopment(share) != null;
  bool get available => known && node.canSend;

  void _restoreCache() {
    final cached = node.cachedDevelopment(share);
    if (cached == null) return;
    state = cached['state'] as String? ?? 'idle';
    queued = cached['queued'] as int? ?? 0;
    unavailableReason = cached['reason'] as String?;
    entries = _cleanCodexHistory(
      (cached['messages'] as List? ?? const []).whereType<Json>().toList(),
    );
    queue = (cached['queue'] as List? ?? const []).whereType<Json>().toList();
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
      state = 'offline';
    } else if ((state == 'offline' && _refreshFuture == null) ||
        (prompt == null && node.pendingPrompt(share) != null)) {
      unawaited(refresh());
    } else if (changed || signaled) {
      if (_reading || sending) {
        _refreshAgain = true;
      } else {
        unawaited(refresh());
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

  List<Json> orderedLiveEntries() {
    final activity = liveEntries.where((entry) => entry['role'] != 'assistant');
    final assistant = liveEntries.where(
      (entry) => entry['role'] == 'assistant',
    );
    return [...activity, if (assistant.isNotEmpty) assistant.last];
  }

  List<Json> displayTimeline() {
    if (entries.isEmpty || liveEntries.isEmpty) {
      return [...entries, ...orderedLiveEntries()];
    }
    final finalIndex = entries.lastIndexWhere(_isFinalAssistant);
    if (finalIndex != entries.length - 1) {
      return [...entries, ...orderedLiveEntries()];
    }
    return [
      ...entries.sublist(0, finalIndex),
      ...orderedLiveEntries(),
      entries[finalIndex],
    ];
  }

  List<Json> waitingEntries() {
    final messageIds = {
      for (final item in entries)
        if (TimelineMerge.requestId(item) case final id) id,
    };
    final serverIds = {
      for (final item in queue)
        if (TimelineMerge.requestId(item) case final id) id,
    };
    final messageTexts = <String, int>{};
    for (final item in entries) {
      final text = TimelineMerge.messageText(item);
      if (text != null) messageTexts[text] = (messageTexts[text] ?? 0) + 1;
    }
    final serverTexts = <String, int>{};
    for (final item in queue) {
      final text = TimelineMerge.messageText(item);
      if (text != null) serverTexts[text] = (serverTexts[text] ?? 0) + 1;
    }
    final result = <Json>[];
    for (final item in pending) {
      final id = TimelineMerge.requestId(item);
      final text = TimelineMerge.messageText(item);
      if (id != null && (serverIds.contains(id) || messageIds.contains(id))) {
        continue;
      }
      if (text != null &&
          ((serverTexts[text] ?? 0) > 0 || (messageTexts[text] ?? 0) > 0)) {
        if ((serverTexts[text] ?? 0) > 0) {
          serverTexts[text] = serverTexts[text]! - 1;
        } else {
          messageTexts[text] = messageTexts[text]! - 1;
        }
        continue;
      }
      result.add(item);
    }
    for (final item in queue) {
      final id = TimelineMerge.requestId(item);
      if (id == null || !messageIds.contains(id)) {
        final text = TimelineMerge.messageText(item);
        if (text != null && (messageTexts[text] ?? 0) > 0) {
          messageTexts[text] = messageTexts[text]! - 1;
          continue;
        }
        result.add(item);
      }
    }
    return result;
  }

  Future<void> refresh({bool force = false}) {
    if (_disposed || (!foreground && !force)) return Future<void>.value();
    final current = _refreshFuture;
    if (current != null) {
      if (force) _refreshAgain = true;
      return current;
    }
    late final Future<void> future;
    future = _refreshImpl(force).whenComplete(() {
      if (!identical(_refreshFuture, future)) return;
      _refreshFuture = null;
      if (_refreshAgain && !_disposed) {
        _refreshAgain = false;
        unawaited(refresh(force: true));
      }
    });
    _refreshFuture = future;
    return future;
  }

  Future<void> _refreshImpl(bool force) async {
    if (_disposed) return;
    _fallback?.cancel();
    _fallback = null;
    _reading = true;
    if (force) {
      manualRefreshing = true;
      _notify();
    }
    try {
      if (!node.online || !known) await node.refresh();
      if (_disposed) return;
      if (!node.online || !known) {
        state = 'offline';
        return;
      }
      final reply = await node.readProject(share, force: true);
      if (_disposed || !known) return;
      final fetched = _cleanCodexHistory(
        TimelineMerge.deduplicateMessages(
          TimelineMerge.markLocal(
            (reply['messages'] as List).whereType<Json>().toList(),
            pending,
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
      final next = TimelineMerge.merge(previous, fetched);
      final nextState = reply['state'] as String? ?? 'offline';
      final nextReason = reply['reason'] as String?;
      final rawQueue = (reply['queue'] as List? ?? const [])
          .whereType<Json>()
          .toList();
      final nextQueue = TimelineMerge.withoutConfirmedQueue(rawQueue, next);
      final nextPrompt =
          (reply['prompt'] as Json?)?['id'] == node.pendingPrompt(share)
          ? reply['prompt'] as Json?
          : null;
      final nextPending = TimelineMerge.withoutConfirmed(pending, fetched);
      final changed =
          state != nextState ||
          unavailableReason != nextReason ||
          queued != nextQueue.length ||
          !TimelineMerge.sameEntries(entries, next) ||
          !TimelineMerge.sameEntries(liveEntries, fetchedLive) ||
          prompt?['id'] != nextPrompt?['id'] ||
          !TimelineMerge.sameQueue(queue, nextQueue) ||
          !TimelineMerge.samePending(pending, nextPending);
      final finalChanged =
          next.isNotEmpty &&
          next.last['role'] == 'assistant' &&
          (entries.isEmpty || entries.last['text'] != next.last['text']);
      state = nextState;
      unavailableReason = nextReason;
      queued = nextQueue.length;
      queue = nextQueue;
      pending = nextPending;
      prompt = nextPrompt;
      if (nextState != 'offline') {
        entries = next;
        liveEntries = fetchedLive;
        if (finalChanged) receipt = null;
      } else {
        liveEntries = const [];
      }
      _nodeRevision = node.revision;
      if (changed || finalChanged) _notify();
      unawaited(
        node.cacheDevelopment(share, {
          ...reply,
          'queued': nextQueue.length,
          'queue': nextQueue,
          'messages': next,
          'pending': nextPending,
        }),
      );
    } catch (_) {
      if (!_disposed) {
        state = 'offline';
        _notify();
      }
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
        _fallback = Timer(delay, () => unawaited(refresh()));
      }
    }
  }

  Future<void> submit(
    String text, {
    String? model,
    String? effort,
    List<Json>? attachments,
  }) async {
    if (!available || text.trim().isEmpty) return;
    final key = uncertain ?? 'dev-${randomToken()}';
    final chooseSessionOptions = state == 'idle' && _sendCount == 0;
    pending = [
      ...pending.where((item) => TimelineMerge.requestId(item) != key),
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
    var removedAsOffline = false;
    try {
      final result = await node.project(
        share,
        text: text,
        request: key,
        model: chooseSessionOptions ? model : null,
        effort: chooseSessionOptions ? effort : null,
        attachments: attachments?.isEmpty == true ? null : attachments,
        allowCachedShare: true,
      );
      if (_disposed) return;
      switch (result['state']) {
        case 'accepted':
        case 'steered':
        case 'queued':
          uncertain = null;
          receipt = switch (result['state']) {
            'steered' => WorkReceipt.steered,
            'queued' => WorkReceipt.queued,
            _ => WorkReceipt.submitted,
          };
          if (result['state'] == 'queued') queued++;
          pending = [
            for (final item in pending)
              TimelineMerge.requestId(item) == key
                  ? {...item, 'delivery': result['state']}
                  : item,
          ];
          if (state == 'idle' || state == 'failed') state = 'running';
          _notify();
        case 'offline':
          removedAsOffline = true;
          pending = pending
              .where((item) => TimelineMerge.requestId(item) != key)
              .toList();
          _notify();
          throw LinkError(result['reason'] as String? ?? '原生 Agent 暂时无法连接');
        default:
          uncertain = key;
          pending = [
            for (final item in pending)
              TimelineMerge.requestId(item) == key
                  ? {...item, 'delivery': 'unknown'}
                  : item,
          ];
          _notify();
      }
    } catch (error) {
      if (!removedAsOffline && !_disposed) {
        uncertain = key;
        pending = [
          for (final item in pending)
            TimelineMerge.requestId(item) == key
                ? {...item, 'delivery': 'unknown'}
                : item,
        ];
        _notify();
      }
      rethrow;
    } finally {
      _sendCount = _sendCount > 0 ? _sendCount - 1 : 0;
      _notify();
      await refresh();
    }
  }

  Future<WorkReceipt?> interrupt() async {
    if (interrupting || !available) return null;
    interrupting = true;
    _fallback?.cancel();
    _notify();
    try {
      final result = await node.interruptProject(share, allowCachedShare: true);
      if (_disposed) return null;
      queued = result['queued'] as int? ?? queued;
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

  void clearUncertain() {
    final key = uncertain;
    uncertain = null;
    if (key != null) {
      pending = pending
          .where((item) => TimelineMerge.requestId(item) != key)
          .toList();
    }
    _notify();
  }

  void _cacheCurrent() {
    unawaited(
      node.cacheDevelopment(share, {
        'state': state,
        'queued': queued,
        'queue': queue,
        'messages': entries,
        'pending': pending,
      }),
    );
  }

  bool _isFinalAssistant(Json entry) =>
      entry['role'] == 'assistant' &&
      (entry['phase'] == 'final' || entry['phase'] == 'final_answer');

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
