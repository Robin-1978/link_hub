import 'dart:async';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:file_picker/file_picker.dart';

import 'identity.dart';
import 'localization.dart';
import 'markup.dart';
import 'project_prompt.dart';
import 'session.dart';
import 'tts.dart';
import 'ui.dart';
import 'wire.dart';

String agentName(String name) => switch (name) {
  'codex' => 'Codex',
  'opencode' => 'OpenCode',
  'claude' => 'Claude Code',
  'pi' => 'Pi',
  'cursor' => 'Cursor Agent',
  'grok-build' => 'Grok Build',
  _ => name,
};

class DevelopmentPage extends StatefulWidget {
  const DevelopmentPage(this.node, this.share, {super.key});
  final NodeSession node;
  final Json share;

  @override
  State<DevelopmentPage> createState() => _DevelopmentState();
}

class _DevelopmentState extends State<DevelopmentPage>
    with WidgetsBindingObserver {
  final draft = TextEditingController();
  NodeSession get node => widget.node;
  String get share => widget.share['id'];
  bool get visible => node.projects.any((s) => s['id'] == share);
  // Keep a cached grant usable while the admin snapshot is being rebuilt.
  // The Node still performs the authoritative grant check on every request.
  bool get known => visible || node.cachedDevelopment(share) != null;
  String get agent => agentName(widget.share["provider"]);
  String state = 'loading';
  int queued = 0;
  String? unavailableReason;
  String? receipt;
  String? uncertain;
  List<Json> entries = [];
  // Provider activity is transient. Keep it out of the durable history so a
  // later snapshot cannot erase or duplicate completed results.
  List<Json> liveEntries = [];
  List<Json> queue = [];
  List<Json> pending = [];
  List<Json> pendingAttachments = [];
  List<Json> modelChoices = [];
  String? selectedModel;
  String? selectedEffort;
  String? currentModel;
  final expandedTools = <String>{};
  Json? prompt;
  Timer? timer;
  bool reading = false, foreground = true, loadingModels = false;
  int sendCount = 0;
  bool get sending => sendCount > 0;
  bool manualRefreshing = false;
  bool interrupting = false;
  bool attaching = false;
  double? attachmentProgress;
  int revision = 0;
  int refreshToken = 0;
  int nodeRevision = -1;
  int nodeChangeSignal = -1;

  ButtonStyle actionButtonStyle(ColorScheme scheme) => IconButton.styleFrom(
    foregroundColor: scheme.primary,
    backgroundColor: scheme.surfaceContainerHighest,
    disabledForegroundColor: scheme.onSurfaceVariant.withValues(alpha: .45),
    disabledBackgroundColor: scheme.surfaceContainerHighest.withValues(
      alpha: .65,
    ),
    side: BorderSide(color: scheme.primary.withValues(alpha: .42)),
    minimumSize: const Size(36, 36),
    padding: const EdgeInsets.all(6),
    tapTargetSize: MaterialTapTargetSize.shrinkWrap,
    visualDensity: VisualDensity.compact,
    shape: const CircleBorder(),
  );

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    node.addListener(changed);
    draft.addListener(_draftChanged);
    final cached = node.cachedDevelopment(share);
    if (cached != null) {
      state = cached['state'] ?? 'idle';
      queued = cached['queued'] as int? ?? 0;
      unavailableReason = cached['reason'] as String?;
      entries = _cleanCodexHistory(
        (cached['messages'] as List? ?? const []).cast<Json>(),
      );
      queue = (cached['queue'] as List? ?? const []).whereType<Json>().toList();
      pending = (cached['pending'] as List? ?? const [])
          .whereType<Json>()
          .toList();
    }
    refresh();
  }

  @override
  void dispose() {
    node.removeListener(changed);
    WidgetsBinding.instance.removeObserver(this);
    draft.removeListener(_draftChanged);
    timer?.cancel();
    refreshToken++;
    draft.dispose();
    super.dispose();
  }

  void _draftChanged() {
    if (mounted) setState(() {});
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState value) {
    foreground = value == AppLifecycleState.resumed;
    timer?.cancel();
    if (foreground) refresh();
  }

  void changed() {
    if (!mounted) return;
    final beforeKnown = known;
    final beforeOnline = node.online;
    final beforeState = state;
    final beforePrompt = prompt?['id'];
    if (node.pendingPrompt(share) != prompt?['id']) prompt = null;
    final changed = node.revision != nodeRevision;
    if (changed) nodeRevision = node.revision;
    final signaled = node.changeSignal != nodeChangeSignal;
    if (signaled) nodeChangeSignal = node.changeSignal;
    if (!known || !node.online) {
      timer?.cancel();
      timer = null;
      prompt = null;
      revision++;
      // Keep the last native output visible while a grant or connection is
      // being re-established. Clearing it here made a transient snapshot gap
      // look like Codex had permanently lost the session.
      state = 'offline';
    } else if ((state == 'offline' && timer == null) ||
        (prompt == null && node.pendingPrompt(share) != null)) {
      unawaited(refresh());
    } else if ((changed || signaled) && !reading && !sending) {
      // Read the native session as soon as the transport announces a change.
      // Do not wait for the slower all-conversations cache synchronization.
      unawaited(refresh());
    }
    if (beforeKnown != known ||
        beforeOnline != node.online ||
        beforeState != state ||
        beforePrompt != prompt?['id']) {
      setState(() {});
    }
  }

  bool _sameEntries(List<Json> a, List<Json> b) {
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

  bool _sameQueue(List<Json> a, List<Json> b) {
    if (a.length != b.length) return false;
    for (var i = 0; i < a.length; i++) {
      if (a[i]['text'] != b[i]['text'] ||
          a[i]['clientRequestId'] != b[i]['clientRequestId']) {
        return false;
      }
    }
    return true;
  }

  bool _samePending(List<Json> a, List<Json> b) {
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

  String? _requestId(Json entry) {
    final value = entry['clientRequestId'];
    return value is String && value.isNotEmpty ? value : null;
  }

  String? _messageText(Json entry) {
    final value = entry['text'];
    return value is String && value.trim().isNotEmpty ? value : null;
  }

  String? _entryId(Json entry) {
    final value = entry['entryId'];
    return value is String && value.isNotEmpty ? value : null;
  }

  bool _sameTimelineMessage(Json a, Json b) {
    final left = _entryId(a);
    final right = _entryId(b);
    if (left != null && right != null) return left == right;
    final requestA = _requestId(a);
    final requestB = _requestId(b);
    if (requestA != null && requestB != null) {
      return requestA == requestB && a['role'] == b['role'];
    }
    return a['role'] == b['role'] &&
        a['kind'] == b['kind'] &&
        a['text'] == b['text'];
  }

  List<Json> _cleanCodexHistory(List<Json> rows) {
    if (widget.share['provider'] != 'codex') return rows;
    return rows.where((entry) {
      if (entry['role'] == 'user') return true;
      if (entry['role'] != 'assistant') return false;
      if (entry['phase'] == null) return true;
      return entry['phase'] == 'final' || entry['phase'] == 'final_answer';
    }).toList();
  }

  List<Json> _mergeTimeline(List<Json> old, List<Json> incoming) {
    if (old.isEmpty) return incoming;
    if (incoming.isEmpty) return old;
    final result = <Json>[...old];
    for (final item in incoming) {
      final index = result.indexWhere((row) {
        if (_sameTimelineMessage(row, item)) return true;
        if (row['entryId'] is String || item['entryId'] is String) return false;
        return row['role'] == item['role'] &&
            row['text'] is String &&
            item['text'] is String &&
            (row['text'] as String).startsWith(item['text'] as String);
      });
      if (index >= 0) {
        final current = result[index];
        if (current['entryId'] is String ||
            item['entryId'] is String ||
            current['text'] is! String ||
            item['text'] is! String ||
            !(current['text'] as String).startsWith(item['text'] as String)) {
          result[index] = item;
        }
      } else {
        result.add(item);
      }
    }
    while (result.length > 120) {
      result.removeAt(0);
    }
    return result;
  }

  List<Json> _withoutConfirmed(List<Json> current, List<Json> messages) {
    final currentIds = {
      for (final item in current)
        if (_requestId(item) case final id) id,
    };
    final confirmed = {
      for (final message in messages)
        if (_requestId(message) case final id when currentIds.contains(id)) id,
    };
    // Older Node versions sent a receipt hash to the native client.  Those
    // native rows cannot carry the app's request id back.  Reconcile them by
    // text as a compatibility fallback, so an already accepted instruction
    // does not stay in the waiting card forever.
    final confirmedText = <String, int>{};
    for (final message in messages) {
      final id = _requestId(message);
      if (id != null && currentIds.contains(id)) continue;
      final text = _messageText(message);
      if (text != null) confirmedText[text] = (confirmedText[text] ?? 0) + 1;
    }
    return current.where((item) {
      final id = _requestId(item);
      if (id != null && confirmed.contains(id)) return false;
      final text = _messageText(item);
      if (text != null && (confirmedText[text] ?? 0) > 0) {
        confirmedText[text] = confirmedText[text]! - 1;
        return false;
      }
      return true;
    }).toList();
  }

  List<Json> _markLocalMessages(List<Json> messages) {
    final local = <String, Json>{};
    for (final item in pending) {
      final id = _requestId(item);
      if (id != null) local[id] = item;
    }
    for (final item in entries.where((item) => item['origin'] == 'app')) {
      final id = _requestId(item);
      if (id != null) local[id] = item;
    }
    final pendingByText = <String, List<Json>>{};
    for (final item in pending) {
      final text = _messageText(item);
      if (text != null) pendingByText.putIfAbsent(text, () => []).add(item);
    }
    final result = <Json>[];
    for (final message in messages) {
      final id = _requestId(message);
      if (local.containsKey(id)) {
        result.add({...message, 'origin': 'app'});
        continue;
      }
      final text = _messageText(message);
      final candidates = text == null ? null : pendingByText[text];
      if (candidates != null && candidates.isNotEmpty) {
        final item = candidates.removeAt(0);
        final pendingId = _requestId(item);
        result.add({
          ...message,
          'clientRequestId': ?pendingId,
          'origin': 'app',
        });
        continue;
      }
      result.add(message);
    }
    return result;
  }

  List<Json> _withoutConfirmedQueue(List<Json> current, List<Json> messages) {
    final messageIds = {
      for (final message in messages)
        if (_requestId(message) case final id) id,
    };
    final messageTexts = <String, int>{};
    for (final message in messages) {
      final text = _messageText(message);
      if (text != null) messageTexts[text] = (messageTexts[text] ?? 0) + 1;
    }
    final result = <Json>[];
    for (final item in current) {
      final id = _requestId(item);
      if (id != null && messageIds.contains(id)) continue;
      final text = _messageText(item);
      if (text != null && (messageTexts[text] ?? 0) > 0) {
        messageTexts[text] = messageTexts[text]! - 1;
        continue;
      }
      result.add(item);
    }
    return result;
  }

  List<Json> _deduplicateMessages(List<Json> messages) {
    final result = <Json>[];
    for (final message in messages) {
      final id = _requestId(message);
      if (message['role'] != 'user') {
        result.add(message);
        continue;
      }
      final index = result.indexWhere(
        (item) =>
            item['role'] == 'user' &&
            ((id != null && _requestId(item) == id) ||
                (item['origin'] != message['origin'] &&
                    _messageText(item) == _messageText(message))),
      );
      if (index < 0) {
        result.add(message);
      } else {
        // The native row is authoritative. It already carries origin=app
        // when it belongs to this phone, so replacing the older copy keeps
        // one visible message without losing its ownership marker.
        result[index] = message;
      }
    }
    return result;
  }

  bool _isFinalAssistant(Json entry) {
    return entry['role'] == 'assistant' &&
        (entry['phase'] == 'final' || entry['phase'] == 'final_answer');
  }

  List<Json> _orderedLiveEntries() {
    final activity = liveEntries
        .where((entry) => entry['role'] != 'assistant')
        .toList();
    final assistant = liveEntries
        .where((entry) => entry['role'] == 'assistant')
        .toList();
    return [...activity, if (assistant.isNotEmpty) assistant.last];
  }

  List<Json> _displayTimeline() {
    if (entries.isEmpty || liveEntries.isEmpty) {
      return [...entries, ..._orderedLiveEntries()];
    }
    // A completed Codex answer is the visual end of a turn. While the native
    // client is still reporting the turn's commentary or tools, keep those
    // transient rows immediately before that answer instead of letting a
    // newer activity card appear below the result.
    final finalIndex = entries.lastIndexWhere(_isFinalAssistant);
    if (finalIndex != entries.length - 1) {
      return [...entries, ..._orderedLiveEntries()];
    }
    return [
      ...entries.sublist(0, finalIndex),
      ..._orderedLiveEntries(),
      entries[finalIndex],
    ];
  }

  List<Json> _waitingEntries() {
    final messageIds = {
      for (final item in entries)
        if (_requestId(item) case final id) id,
    };
    final serverIds = {
      for (final item in queue)
        if (_requestId(item) case final id) id,
    };
    final messageTexts = <String, int>{};
    for (final item in entries) {
      final text = _messageText(item);
      if (text != null) messageTexts[text] = (messageTexts[text] ?? 0) + 1;
    }
    final serverTexts = <String, int>{};
    for (final item in queue) {
      final text = _messageText(item);
      if (text != null) serverTexts[text] = (serverTexts[text] ?? 0) + 1;
    }
    final result = <Json>[];
    for (final item in pending) {
      final id = _requestId(item);
      final text = _messageText(item);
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
      final id = _requestId(item);
      if (id == null || !messageIds.contains(id)) {
        final text = _messageText(item);
        if (text != null && (messageTexts[text] ?? 0) > 0) {
          messageTexts[text] = messageTexts[text]! - 1;
          continue;
        }
        result.add(item);
      }
    }
    return result;
  }

  Future<void> refresh({bool force = false}) async {
    if ((reading && !force) || sending || !foreground) {
      return;
    }
    timer?.cancel();
    final token = ++refreshToken;
    if (force && mounted) {
      setState(() => manualRefreshing = true);
    }
    reading = true;
    try {
      // A hard refresh of this page must not wait for NodeSession.refresh(),
      // which also synchronizes every normal chat. Read the selected native
      // session directly while the binding is online and known. Full session
      // recovery is still needed when the connection or grant snapshot is
      // genuinely missing.
      if (!node.online || !known) await node.refresh();
      if (!mounted || token != refreshToken) return;
      if (!node.online || !known) {
        if (state != 'offline') setState(() => state = 'offline');
        return;
      }
      final reply = await node.readProject(share, force: true);
      if (!mounted || !known || token != refreshToken) return;
      final fetched = _cleanCodexHistory(
        _deduplicateMessages(
          _markLocalMessages((reply['messages'] as List).cast<Json>()),
        ),
      );
      final fetchedLive = _deduplicateMessages(
        (reply['live'] as List? ?? const []).whereType<Json>().toList(),
      );
      final previous = _cleanCodexHistory(_deduplicateMessages(entries));
      // A native page is a bounded projection. Merge it into the richer local
      // timeline by stable entry id instead of replacing cached results with
      // a shorter page that may omit older assistant output.
      final next = _mergeTimeline(previous, fetched);
      final nextState = reply['state'] as String? ?? 'offline';
      final nextReason = reply['reason'] as String?;
      final rawQueue = (reply['queue'] as List? ?? const [])
          .whereType<Json>()
          .toList();
      final nextQueue = _withoutConfirmedQueue(rawQueue, next);
      final nextQueued = nextQueue.length;
      final candidatePrompt = reply['prompt'] as Json?;
      final nextPrompt = candidatePrompt?['id'] == node.pendingPrompt(share)
          ? candidatePrompt
          : null;
      final nextPending = _withoutConfirmed(pending, fetched);
      final stateChanged = state != nextState;
      final entriesChanged = !_sameEntries(entries, next);
      final liveChanged = !_sameEntries(liveEntries, fetchedLive);
      final promptChanged = prompt?['id'] != nextPrompt?['id'];
      // Background reads should never briefly render a loading state. The
      // event signal already tells the user that new output arrived.
      reading = false;
      final queuedChanged = queued != nextQueued;
      final reasonChanged = unavailableReason != nextReason;
      final queueChanged = !_sameQueue(queue, nextQueue);
      final pendingChanged = !_samePending(pending, nextPending);
      if (stateChanged ||
          entriesChanged ||
          liveChanged ||
          promptChanged ||
          queuedChanged ||
          reasonChanged ||
          queueChanged ||
          pendingChanged) {
        setState(() {
          state = nextState;
          queued = nextQueued;
          unavailableReason = nextReason;
          queue = nextQueue;
          pending = nextPending;
          prompt = nextPrompt;
          if (nextState != 'offline') {
            if (next.isNotEmpty &&
                next.last['role'] == 'assistant' &&
                (entries.isEmpty ||
                    entries.last["text"] != next.last['text'])) {
              receipt = null;
            }
            entries = next;
            liveEntries = fetchedLive;
          } else {
            liveEntries = const [];
          }
        });
      }
      nodeRevision = node.revision;
      unawaited(
        node.cacheDevelopment(share, {
          ...reply,
          'queued': nextQueued,
          'queue': nextQueue,
          'messages': next,
          'pending': nextPending,
        }),
      );
    } catch (_) {
      if (mounted && token == refreshToken && state != 'offline') {
        setState(() => state = 'offline');
      }
    } finally {
      if (token == refreshToken) {
        reading = false;
        if (force && mounted) {
          setState(() => manualRefreshing = false);
        }
        if (mounted && foreground && known && node.online && !sending) {
          final fallback = state == 'running' || receipt != null
              // sync.changed is the normal path. This quiet read is a
              // recovery path for a missed notification or a relay switch.
              // Keep it low-frequency so a busy Agent is not polled every few
              // seconds. refresh() only rebuilds when the snapshot differs.
              ? const Duration(seconds: 15)
              : const Duration(seconds: 30);
          timer = Timer(fallback, refresh);
        }
      }
    }
  }

  void exitToWorkbench() {
    if (sending || interrupting) {
      notice(
        context,
        tr(
          context,
          '当前操作正在提交，请稍候',
          'This action is being submitted. Please wait.',
        ),
      );
      return;
    }
    Navigator.of(context).popUntil((route) => route.isFirst);
  }

  Future<void> submit() async {
    if (attaching || !known || !node.canSend) return;
    final text = draft.text.trim();
    if (text.isEmpty) return;
    final key = uncertain ?? 'dev-${randomToken()}';
    final attachments = List<Json>.from(pendingAttachments);
    final chooseSessionOptions = state == 'idle' && sendCount == 0;
    draft.clear();
    setState(() {
      pending = [
        ...pending.where((item) => _requestId(item) != key),
        <String, dynamic>{
          'role': 'user',
          'text': text,
          'clientRequestId': key,
          'origin': 'app',
          'delivery': 'sending',
        },
      ];
      pendingAttachments = [];
      sendCount++;
      revision++;
      refreshToken++;
      reading = false;
    });
    unawaited(
      node.cacheDevelopment(share, {
        'state': state,
        'queued': queued,
        'queue': queue,
        'messages': entries,
        'pending': pending,
      }),
    );
    timer?.cancel();
    try {
      final result = await node.project(
        share,
        text: text,
        request: key,
        model: chooseSessionOptions ? selectedModel : null,
        effort: chooseSessionOptions ? selectedEffort : null,
        attachments: attachments.isEmpty ? null : attachments,
        allowCachedShare: true,
      );
      if (!mounted || !known) return;
      var accepted = false;
      switch (result['state']) {
        case 'accepted':
        case 'queued':
          accepted = true;
          uncertain = null;
          receipt = result['state'] == 'queued'
              ? tr(
                  context,
                  '已排队，当前工作完成后继续',
                  'Queued. It will continue when the current work finishes.',
                )
              : tr(
                  context,
                  '指令已提交，等待进度',
                  'Instruction submitted. Waiting for progress.',
                );
          if (result['state'] == 'queued') {
            queued++;
          }
          pending = [
            for (final item in pending)
              _requestId(item) == key
                  ? {...item, 'delivery': result['state']}
                  : item,
          ];
        case 'offline':
          pending = pending.where((item) => _requestId(item) != key).toList();
          notice(
            context,
            result['reason'] as String? ??
                tr(
                  context,
                  '电脑上的 $agent 暂时无法连接，指令未提交',
                  'The $agent on ${node.label} is unavailable. The instruction was not submitted.',
                ),
          );
        default:
          uncertain = key;
          pending = [
            for (final item in pending)
              _requestId(item) == key ? {...item, 'delivery': 'unknown'} : item,
          ];
      }
      if (accepted && mounted) {
        setState(() {
          if (state == 'idle' || state == 'failed') state = 'running';
        });
        unawaited(
          node.cacheDevelopment(share, {
            'state': 'running',
            'queued': queued,
            'queue': queue,
            'messages': entries,
            'pending': pending,
          }),
        );
      }
    } catch (e) {
      if (mounted && known) {
        uncertain = key;
        setState(() {
          pending = [
            for (final item in pending)
              _requestId(item) == key ? {...item, 'delivery': 'unknown'} : item,
          ];
        });
      }
    } finally {
      if (mounted) {
        setState(() => sendCount = sendCount > 0 ? sendCount - 1 : 0);
        await refresh();
      }
    }
  }

  Future<void> pickAttachments() async {
    if (attaching || !known || !node.canSend) return;
    final picked = await FilePicker.pickFiles(type: FileType.any);
    if (!mounted || picked.isEmpty) return;
    final sizes = <int>[for (final file in picked) (await file.length()) ?? 0];
    final total = sizes.fold<int>(0, (sum, size) => sum + size);
    var completed = 0;
    setState(() {
      attaching = true;
      attachmentProgress = total > 0 ? 0 : null;
    });
    try {
      final uploaded = <Json>[];
      for (var i = 0; i < picked.length; i++) {
        final file = picked[i];
        if (file.path == null) {
          throw const LinkError('无法读取所选文件');
        }
        uploaded.add(
          await node.uploadAttachment(
            File(file.path!),
            onProgress: (done, size) {
              if (!mounted || total <= 0) return;
              setState(
                () => attachmentProgress =
                    (completed + done) / total.clamp(1, 1 << 60),
              );
            },
          ),
        );
        completed += sizes[i];
      }
      if (mounted) {
        setState(
          () => pendingAttachments = [...pendingAttachments, ...uploaded],
        );
      }
    } catch (error) {
      if (mounted) notice(context, error);
    } finally {
      if (mounted) {
        setState(() {
          attaching = false;
          attachmentProgress = null;
        });
      }
    }
  }

  Future<void> interrupt() async {
    if (interrupting || !known || !node.canSend) return;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const LocalizedText('停止当前运行？', english: 'Stop the current run?'),
        content: Text(
          queued > 0
              ? tr(
                  context,
                  '当前 turn 会停止，已有 $queued 条排队指令保留，并从第一条继续。',
                  'The current turn will stop. $queued queued instructions will stay and continue from the first one.',
                )
              : tr(
                  context,
                  '当前 turn 会停止，已产生的文件修改会保留。',
                  'The current turn will stop. File changes already made will remain.',
                ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const LocalizedText('取消', english: 'Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: Text(
              queued > 0
                  ? tr(context, '停止并继续队列', 'Stop and continue queue')
                  : tr(context, '停止当前', 'Stop current run'),
            ),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    setState(() {
      interrupting = true;
      refreshToken++;
    });
    timer?.cancel();
    try {
      final result = await node.interruptProject(share, allowCachedShare: true);
      if (!mounted) return;
      final nextQueued = result['queued'] as int? ?? queued;
      final resultState = result['state'];
      setState(() {
        queued = nextQueued;
        receipt = switch (resultState) {
          'continued' => tr(
            context,
            '已停止当前，已启动排队队列（共 $nextQueued 条）',
            'Current run stopped. The queue has started with $nextQueued instruction(s).',
          ),
          'interrupted' => tr(
            context,
            '当前运行已停止，已产生的修改保留',
            'Current run stopped. Existing changes were kept.',
          ),
          'idle' => tr(context, '当前没有正在运行的指令', 'No instruction is running.'),
          _ => null,
        };
        if (resultState == 'continued') state = 'running';
      });
      await refresh(force: true);
    } catch (error) {
      if (mounted) notice(context, error);
    } finally {
      if (mounted) setState(() => interrupting = false);
    }
  }

  String modelLabel(Json model) => model['title'] ?? model['id'];

  String get chosenModelLabel {
    if (selectedModel != null) {
      final item = modelChoices
          .where((m) => m['id'] == selectedModel)
          .firstOrNull;
      return item == null ? selectedModel! : modelLabel(item);
    }
    if (currentModel != null) return currentModel!;
    return tr(context, '会话模型', 'Session model');
  }

  String get chosenEffortLabel =>
      selectedEffort ?? tr(context, '默认强度', 'Default effort');

  String toolPreview(String text) {
    final split = text.indexOf('\n\n');
    final head = (split < 0 ? text : text.substring(0, split))
        .replaceAll(RegExp(r'\s+'), ' ')
        .trim();
    final output = split < 0 ? '' : text.substring(split + 2).trim();
    if (output.isEmpty) return text;
    // Tool output is useful as evidence, but a full terminal dump makes the
    // mobile timeline hard to scan. Keep the collapsed preview to one line
    // and leave the complete result behind the existing expand action.
    final excerpt = output.replaceAll(RegExp(r'\s+'), ' ').trim();
    final compact = excerpt.length <= 180
        ? excerpt
        : '${excerpt.substring(0, 180)}…';
    return '$head · $compact';
  }

  bool toolNeedsCollapse(String text) {
    final split = text.indexOf('\n\n');
    return split >= 0 && text.substring(split + 2).trim().length > 180;
  }

  List<Json> _fileChanges(Json entry) => [
    for (final item in (entry['changes'] as List? ?? const []))
      if (item is Json && item['path'] is String) item,
  ];

  Color _diffColor(BuildContext context, String line) {
    final scheme = Theme.of(context).colorScheme;
    if (line.startsWith('+++') || line.startsWith('---')) {
      return scheme.onSurfaceVariant;
    }
    if (line.startsWith('+')) return Colors.green.shade700;
    if (line.startsWith('-')) return Colors.red.shade700;
    if (line.startsWith('@@')) return scheme.primary;
    return scheme.onSurface;
  }

  Future<void> _showDiff(Json entry) async {
    final changes = _fileChanges(entry);
    if (changes.isEmpty) return;
    await showModalBottomSheet<void>(
      context: context,
      useSafeArea: true,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (context) {
        final scheme = Theme.of(context).colorScheme;
        return FractionallySizedBox(
          heightFactor: .88,
          child: ListView(
            padding: const EdgeInsets.fromLTRB(14, 0, 14, 24),
            children: [
              Text(
                tr(context, '文件变更', 'File changes'),
                style: Theme.of(context).textTheme.titleLarge,
              ),
              const SizedBox(height: 8),
              for (final change in changes) ...[
                Row(
                  children: [
                    Icon(
                      Icons.insert_drive_file_outlined,
                      size: 17,
                      color: scheme.primary,
                    ),
                    const SizedBox(width: 6),
                    Expanded(
                      child: Text(
                        change['path'],
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(fontWeight: FontWeight.w700),
                      ),
                    ),
                    if (change['changeKind'] is String)
                      BadgeText(change['changeKind'], color: scheme.primary),
                  ],
                ),
                const SizedBox(height: 6),
                Container(
                  width: double.infinity,
                  padding: const EdgeInsets.all(10),
                  decoration: BoxDecoration(
                    color: scheme.surfaceContainerHighest,
                    borderRadius: BorderRadius.circular(10),
                  ),
                  child: SelectableText.rich(
                    TextSpan(
                      children: [
                        for (final line
                            in (change['diff'] as String? ?? '').split('\n'))
                          TextSpan(
                            text: '$line\n',
                            style: TextStyle(
                              color: _diffColor(context, line),
                              fontFamily: 'monospace',
                              fontSize: 12,
                              height: 1.35,
                            ),
                          ),
                      ],
                    ),
                  ),
                ),
                const SizedBox(height: 16),
              ],
            ],
          ),
        );
      },
    );
  }

  Widget _fileChangeCard(BuildContext context, Json entry) {
    final scheme = Theme.of(context).colorScheme;
    final changes = _fileChanges(entry);
    if (changes.isEmpty) return const SizedBox.shrink();
    final paths = changes.map((item) => item['path'] as String).toList();
    return Align(
      alignment: Alignment.center,
      child: SizedBox(
        width: double.infinity,
        child: Card(
          color: scheme.surfaceContainerHighest,
          margin: const EdgeInsets.only(bottom: 12),
          child: InkWell(
            borderRadius: BorderRadius.circular(12),
            onTap: () => _showDiff(entry),
            child: Padding(
              padding: const EdgeInsets.fromLTRB(12, 10, 8, 10),
              child: Row(
                children: [
                  Icon(Icons.difference_outlined, color: scheme.primary),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          tr(context, '文件变更', 'File changes'),
                          style: TextStyle(
                            color: scheme.primary,
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                        Text(
                          paths.join(' · '),
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(
                            fontSize: 12,
                            color: scheme.onSurfaceVariant,
                          ),
                        ),
                      ],
                    ),
                  ),
                  const Icon(Icons.chevron_right_rounded),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  Future<bool> _loadModels() async {
    if (loadingModels) return false;
    setState(() => loadingModels = true);
    try {
      final result = await node.models(share, allowCachedShare: true);
      if (!mounted) return false;
      modelChoices = (result['models'] as List? ?? const []).cast<Json>();
      currentModel = result['current'];
      return true;
    } catch (error) {
      if (mounted) notice(context, error);
      return false;
    } finally {
      if (mounted) setState(() => loadingModels = false);
    }
  }

  Future<void> chooseModel() async {
    if (!await _loadModels() || !mounted) return;
    await showModalBottomSheet<void>(
      context: context,
      showDragHandle: true,
      builder: (context) => SafeArea(
        child: ListView(
          shrinkWrap: true,
          padding: const EdgeInsets.fromLTRB(16, 0, 16, 24),
          children: [
            ListTile(
              title: Text(tr(context, '选择模型', 'Choose model')),
              subtitle: Text(
                tr(
                  context,
                  '不选择时沿用原生会话当前模型，只影响下一条指令。',
                  'Without a selection, the native session model is used. This affects the next instruction only.',
                ),
              ),
            ),
            ListTile(
              leading: const Icon(Icons.auto_awesome_outlined),
              title: const LocalizedText(
                '沿用会话模型',
                english: 'Use session model',
              ),
              subtitle: Text(
                currentModel ??
                    tr(
                      context,
                      '由原生 Agent 客户端决定',
                      'Chosen by the native Agent client',
                    ),
              ),
              trailing: selectedModel == null
                  ? const Icon(Icons.check, color: teal)
                  : null,
              onTap: () {
                setState(() {
                  selectedModel = null;
                  selectedEffort = null;
                });
                Navigator.pop(context);
              },
            ),
            for (final model in modelChoices)
              ListTile(
                leading: const Icon(Icons.smart_toy_outlined),
                title: Text(modelLabel(model)),
                subtitle: Text(model['id']),
                trailing: selectedModel == model['id']
                    ? const Icon(Icons.check, color: teal)
                    : null,
                onTap: () {
                  setState(() {
                    selectedModel = model['id'];
                    selectedEffort = null;
                  });
                  Navigator.pop(context);
                },
              ),
            if (modelChoices.isEmpty)
              Padding(
                padding: EdgeInsets.all(20),
                child: LocalizedText(
                  '当前客户端没有返回可切换的模型，将继续使用会话默认模型。',
                  english:
                      'The client returned no selectable models. The session default will be used.',
                ),
              ),
          ],
        ),
      ),
    );
  }

  Future<void> chooseEffort() async {
    if (!await _loadModels() || !mounted) return;
    final rawModelId = selectedModel ?? currentModel;
    // OpenCode reports the active variant as provider/model#variant.  The
    // model catalog stores variants in the model row, so compare its base id.
    final modelId = rawModelId?.split('#').first;
    final model = modelChoices
        .where((item) => item['id'] == modelId)
        .firstOrNull;
    final efforts = (model?['efforts'] as List? ?? const []).cast<String>();
    if (efforts.isEmpty) {
      notice(
        context,
        tr(
          context,
          '当前模型没有可选的推理强度',
          'This model has no selectable reasoning levels.',
        ),
      );
      return;
    }
    await showModalBottomSheet<void>(
      context: context,
      showDragHandle: true,
      builder: (context) => SafeArea(
        child: ListView(
          shrinkWrap: true,
          padding: const EdgeInsets.only(bottom: 24),
          children: [
            ListTile(
              title: const LocalizedText('推理强度', english: 'Reasoning effort'),
              subtitle: Text(
                model == null
                    ? tr(context, '当前模型', 'Current model')
                    : modelLabel(model),
              ),
            ),
            ListTile(
              title: const LocalizedText('默认', english: 'Default'),
              trailing: selectedEffort == null
                  ? const Icon(Icons.check, color: teal)
                  : null,
              onTap: () {
                setState(() => selectedEffort = null);
                Navigator.pop(context);
              },
            ),
            for (final effort in efforts)
              ListTile(
                title: Text(effort),
                trailing: selectedEffort == effort
                    ? const Icon(Icons.check, color: teal)
                    : null,
                onTap: () {
                  setState(() => selectedEffort = effort);
                  Navigator.pop(context);
                },
              ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final available = node.canSend && known;
    final waiting = _waitingEntries();
    final status = !known
        ? tr(context, '已停止分享', 'Sharing stopped')
        : node.connecting
        ? tr(context, '正在同步', 'Syncing')
        : !node.online
        ? tr(context, '电脑离线', 'Computer offline')
        : switch (state) {
            'idle' => tr(context, '可以继续', 'Ready'),
            'waiting' =>
              prompt == null
                  ? tr(context, '等待中', 'Waiting')
                  : tr(context, '等你确认', 'Needs your confirmation'),
            'running' => tr(context, '进行中', 'Running'),
            'failed' => tr(context, '上一轮未完成', 'Previous run incomplete'),
            'offline' => tr(context, '$agent 未就绪', '$agent not ready'),
            'unknown' => tr(context, '$agent 读取超时', '$agent read timed out'),
            _ => tr(context, '正在连接', 'Connecting'),
          };
    final reason = !node.online
        ? tr(
            context,
            '电脑离线，连接恢复后会自动读取最新进度。',
            'The computer is offline. Latest progress will be read after it reconnects.',
          )
        : unavailableReason ??
              tr(
                context,
                '$agent 尚未就绪，请先在电脑上启动并登录原生客户端。',
                '$agent is not ready. Start and sign in to the native client on the computer first.',
              );
    final canStop =
        available &&
        prompt == null &&
        (state == 'running' || state == 'waiting');
    final timeline = _displayTimeline();
    return PopScope(
      canPop: !sending && !interrupting,
      child: Scaffold(
        appBar: AppBar(
          title: Text(
            widget.share['title'],
            overflow: TextOverflow.ellipsis,
            style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700),
          ),
          actions: [
            IconButton(
              onPressed: node.connecting ? null : () => refresh(force: true),
              icon: manualRefreshing || node.connecting
                  ? const SizedBox.square(
                      dimension: 18,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  : const Icon(Icons.refresh_rounded),
              tooltip: tr(context, '重新读取最新进度', 'Read latest progress'),
            ),
            IconButton(
              onPressed: sending || interrupting ? null : exitToWorkbench,
              icon: const Icon(Icons.dashboard_outlined),
              tooltip: tr(context, '回到工作台', 'Back to Workbench'),
            ),
          ],
        ),
        body: SafeArea(
          child: Center(
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 760),
              child: Column(
                children: [
                  Container(
                    margin: const EdgeInsets.fromLTRB(14, 4, 14, 4),
                    padding: const EdgeInsets.fromLTRB(12, 6, 8, 6),
                    decoration: BoxDecoration(
                      color: scheme.surface,
                      borderRadius: BorderRadius.circular(14),
                      border: Border.all(color: scheme.outlineVariant),
                    ),
                    child: Row(
                      crossAxisAlignment: CrossAxisAlignment.center,
                      children: [
                        Container(
                          width: 30,
                          height: 30,
                          decoration: BoxDecoration(
                            color: teal.withValues(alpha: .1),
                            borderRadius: BorderRadius.circular(10),
                          ),
                          child: const Icon(
                            Icons.smart_toy_outlined,
                            color: teal,
                            size: 19,
                          ),
                        ),
                        const SizedBox(width: 8),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            mainAxisAlignment: MainAxisAlignment.center,
                            children: [
                              Text(
                                '$agent · ${node.label}',
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                                style: const TextStyle(
                                  fontSize: 14,
                                  fontWeight: FontWeight.w700,
                                ),
                              ),
                            ],
                          ),
                        ),
                        PopupMenuButton<String>(
                          enabled: available && !loadingModels,
                          tooltip: tr(
                            context,
                            '模型与推理设置 · $chosenModelLabel · $chosenEffortLabel',
                            'Model and reasoning settings · $chosenModelLabel · $chosenEffortLabel',
                          ),
                          icon: loadingModels
                              ? const SizedBox.square(
                                  dimension: 18,
                                  child: CircularProgressIndicator(
                                    strokeWidth: 2,
                                  ),
                                )
                              : const Icon(Icons.tune_rounded, size: 20),
                          onSelected: (value) {
                            if (value == 'model') {
                              unawaited(chooseModel());
                            } else {
                              unawaited(chooseEffort());
                            }
                          },
                          itemBuilder: (context) => [
                            PopupMenuItem(
                              value: 'model',
                              child: Text(
                                tr(
                                  context,
                                  '模型 · $chosenModelLabel',
                                  'Model · $chosenModelLabel',
                                ),
                              ),
                            ),
                            PopupMenuItem(
                              value: 'effort',
                              child: Text(
                                tr(
                                  context,
                                  '推理强度 · $chosenEffortLabel',
                                  'Reasoning · $chosenEffortLabel',
                                ),
                              ),
                            ),
                          ],
                        ),
                        if (canStop)
                          Tooltip(
                            message: queued > 0
                                ? tr(
                                    context,
                                    '停止当前，继续队列',
                                    'Stop current, continue queue',
                                  )
                                : tr(context, '停止当前运行', 'Stop current run'),
                            child: IconButton(
                              onPressed: interrupting || sending
                                  ? null
                                  : interrupt,
                              style: actionButtonStyle(scheme),
                              icon: interrupting
                                  ? const SizedBox.square(
                                      dimension: 16,
                                      child: CircularProgressIndicator(
                                        strokeWidth: 2,
                                      ),
                                    )
                                  : Icon(
                                      queued > 0
                                          ? Icons.skip_next_rounded
                                          : Icons.stop_circle_outlined,
                                      size: 18,
                                    ),
                            ),
                          ),
                        const SizedBox(width: 2),
                        BadgeText(
                          status,
                          color: state == 'waiting'
                              ? teal
                              : state == 'offline' ||
                                    state == 'unknown' ||
                                    !available
                              ? amber
                              : teal,
                        ),
                      ],
                    ),
                  ),
                  if ((state == 'offline' || state == 'unknown') && known)
                    Container(
                      margin: const EdgeInsets.fromLTRB(14, 0, 14, 6),
                      padding: const EdgeInsets.symmetric(
                        horizontal: 14,
                        vertical: 10,
                      ),
                      decoration: BoxDecoration(
                        color: scheme.tertiaryContainer,
                        borderRadius: BorderRadius.circular(14),
                        border: Border.all(color: amber.withValues(alpha: .3)),
                      ),
                      child: Row(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          const Icon(Icons.warning_amber_rounded, color: amber),
                          const SizedBox(width: 9),
                          Expanded(
                            child: Text(
                              reason,
                              style: const TextStyle(fontSize: 13),
                            ),
                          ),
                        ],
                      ),
                    ),
                  Expanded(
                    child: timeline.isEmpty
                        ? Center(
                            child: SingleChildScrollView(
                              child: Hint(
                                Icons.terminal_rounded,
                                tr(context, '开始工作', 'Start working'),
                                state == 'offline' || state == 'unknown'
                                    ? reason
                                    : tr(
                                        context,
                                        '描述下一步要做的事，$agent 会在这台电脑的原会话中继续。这里显示分享后的进度。',
                                        'Describe the next step. $agent will continue in the native session on this computer, and shared progress will appear here.',
                                      ),
                              ),
                            ),
                          )
                        : ListView.builder(
                            reverse: true,
                            keyboardDismissBehavior:
                                ScrollViewKeyboardDismissBehavior.onDrag,
                            padding: const EdgeInsets.all(16),
                            itemCount: timeline.length,
                            itemBuilder: (context, i) {
                              final e = timeline[timeline.length - 1 - i];
                              if (e['kind'] == 'file_change' &&
                                  _fileChanges(e).isNotEmpty) {
                                return _fileChangeCard(context, e);
                              }
                              final own =
                                  e['role'] == 'user' &&
                                  e['origin'] != 'native';
                              final intermediate =
                                  !own && e['role'] != 'assistant';
                              final role = e['role'];
                              final text = e['text'] as String? ?? '';
                              final finalAssistant =
                                  role == 'assistant' &&
                                  e['live'] != true &&
                                  (e['phase'] == 'final' ||
                                      e['phase'] == 'final_answer');
                              final liveAssistant =
                                  role == 'assistant' && !finalAssistant;
                              final entryId = ttsEntryId(share, e);
                              final collapsible =
                                  role == 'tool' && toolNeedsCollapse(text);
                              final collapsed =
                                  collapsible && !expandedTools.contains(text);
                              final displayText = collapsed
                                  ? toolPreview(text)
                                  : text;
                              final label = role == 'user'
                                  ? (own
                                        ? tr(context, '你', 'You')
                                        : tr(context, '原生会话', 'Native session'))
                                  : role == 'assistant'
                                  ? (liveAssistant
                                        ? tr(
                                            context,
                                            '$agent · 进行中',
                                            '$agent · In progress',
                                          )
                                        : agent)
                                  : role == 'tool'
                                  ? tr(context, '执行过程', 'Tool output')
                                  : tr(context, '进度', 'Progress');
                              final accent = role == 'user'
                                  ? scheme.primary
                                  : role == 'assistant'
                                  ? scheme.secondary
                                  : role == 'tool'
                                  ? scheme.tertiary
                                  : scheme.error;
                              final cardColor = role == 'user'
                                  ? scheme.primaryContainer
                                  : role == 'assistant'
                                  ? scheme.surface
                                  : role == 'tool'
                                  ? scheme.surfaceContainerHighest
                                  : scheme.tertiaryContainer;
                              final icon = role == 'user'
                                  ? Icons.person_outline_rounded
                                  : role == 'assistant'
                                  ? Icons.smart_toy_outlined
                                  : role == 'tool'
                                  ? Icons.terminal_rounded
                                  : Icons.timeline_rounded;
                              return Container(
                                width: double.infinity,
                                margin: const EdgeInsets.only(bottom: 12),
                                padding: const EdgeInsets.all(14),
                                decoration: BoxDecoration(
                                  color: cardColor,
                                  borderRadius: BorderRadius.circular(16),
                                  border: Border.all(
                                    color: accent.withValues(alpha: .18),
                                  ),
                                  boxShadow: const [
                                    BoxShadow(
                                      color: Color(0x080c3540),
                                      blurRadius: 8,
                                      offset: Offset(0, 3),
                                    ),
                                  ],
                                ),
                                child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Row(
                                      children: [
                                        Icon(icon, size: 16, color: accent),
                                        const SizedBox(width: 6),
                                        Text(
                                          label,
                                          style: TextStyle(
                                            color: accent,
                                            fontSize: 12,
                                            fontWeight: FontWeight.w700,
                                          ),
                                        ),
                                      ],
                                    ),
                                    const SizedBox(height: 7),
                                    MarkupText(
                                      displayText,
                                      dense: intermediate,
                                    ),
                                    if (role == 'assistant' &&
                                        text.trim().isNotEmpty)
                                      Align(
                                        alignment: Alignment.centerRight,
                                        child: Padding(
                                          padding: const EdgeInsets.only(
                                            top: 5,
                                          ),
                                          child: Row(
                                            mainAxisSize: MainAxisSize.min,
                                            children: [
                                              TtsButton(
                                                entryId,
                                                text,
                                                color: accent,
                                              ),
                                              MarkdownCopyButton(
                                                text,
                                                color: accent,
                                              ),
                                            ],
                                          ),
                                        ),
                                      ),
                                    if (collapsible)
                                      Align(
                                        alignment: Alignment.centerRight,
                                        child: TextButton.icon(
                                          onPressed: () => setState(() {
                                            if (collapsed) {
                                              expandedTools.add(text);
                                            } else {
                                              expandedTools.remove(text);
                                            }
                                          }),
                                          icon: Icon(
                                            collapsed
                                                ? Icons.unfold_more_rounded
                                                : Icons.unfold_less_rounded,
                                            size: 17,
                                          ),
                                          label: Text(
                                            collapsed
                                                ? tr(
                                                    context,
                                                    '展开完整结果',
                                                    'Show full output',
                                                  )
                                                : tr(
                                                    context,
                                                    '收起结果',
                                                    'Collapse output',
                                                  ),
                                          ),
                                        ),
                                      ),
                                  ],
                                ),
                              );
                            },
                          ),
                  ),
                  if (available && prompt != null)
                    ListTile(
                      tileColor: scheme.surface,
                      leading: const Icon(
                        Icons.front_hand_outlined,
                        color: amber,
                      ),
                      title: Text(
                        prompt!['kind'] == 'permission'
                            ? tr(context, '允许这次操作吗？', 'Allow this operation?')
                            : tr(
                                context,
                                '$agent 有问题想问你',
                                '$agent has a question for you',
                              ),
                      ),
                      trailing: FilledButton.tonal(
                        onPressed: () async {
                          await showProjectPrompt(
                            context,
                            node,
                            widget.share,
                            prompt!,
                          );
                          if (mounted) await refresh();
                        },
                        child: LocalizedText('查看', english: 'Review'),
                      ),
                    )
                  else if (receipt != null && uncertain == null)
                    Padding(
                      padding: const EdgeInsets.all(8),
                      child: Text(
                        receipt!,
                        style: const TextStyle(color: teal),
                      ),
                    ),
                  if (uncertain != null)
                    ListTile(
                      title: LocalizedText(
                        '提交结果待核对，请先查看进度。',
                        english:
                            'The submission result needs review. Check the progress first.',
                      ),
                      trailing: TextButton(
                        onPressed: sending
                            ? null
                            : () => setState(() {
                                final key = uncertain;
                                uncertain = null;
                                if (key != null) {
                                  pending = pending
                                      .where((item) => _requestId(item) != key)
                                      .toList();
                                }
                                draft.clear();
                              }),
                        child: LocalizedText('清除', english: 'Clear'),
                      ),
                    ),
                  if (known)
                    Material(
                      color: scheme.surface,
                      child: Padding(
                        padding: const EdgeInsets.fromLTRB(14, 10, 14, 12),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            if (pendingAttachments.isNotEmpty)
                              Padding(
                                padding: const EdgeInsets.only(bottom: 8),
                                child: Wrap(
                                  spacing: 6,
                                  runSpacing: 4,
                                  children: [
                                    for (final attachment in pendingAttachments)
                                      InputChip(
                                        avatar: const Icon(
                                          Icons.attach_file_rounded,
                                          size: 16,
                                        ),
                                        label: Text(
                                          attachment['name'] as String? ?? '附件',
                                          overflow: TextOverflow.ellipsis,
                                        ),
                                        onDeleted: attaching
                                            ? null
                                            : () => setState(
                                                () => pendingAttachments.remove(
                                                  attachment,
                                                ),
                                              ),
                                      ),
                                  ],
                                ),
                              ),
                            if (waiting.isNotEmpty || queued > 0) ...[
                              Builder(
                                builder: (context) {
                                  final count = waiting.isNotEmpty
                                      ? waiting.length
                                      : queued;
                                  final preview = waiting.firstOrNull?['text'];
                                  final text = tr(
                                    context,
                                    '等待队列 · $count 条${preview is String && preview.isNotEmpty ? ' · $preview' : ''}',
                                    'Queue · $count${preview is String && preview.isNotEmpty ? ' · $preview' : ''}',
                                  );
                                  return Row(
                                    children: [
                                      Icon(
                                        Icons.queue_rounded,
                                        size: 15,
                                        color: scheme.primary,
                                      ),
                                      const SizedBox(width: 5),
                                      Expanded(
                                        child: Text(
                                          text,
                                          maxLines: 1,
                                          overflow: TextOverflow.ellipsis,
                                          style: TextStyle(
                                            fontSize: 11.5,
                                            color: scheme.primary,
                                          ),
                                        ),
                                      ),
                                    ],
                                  );
                                },
                              ),
                              const SizedBox(height: 6),
                            ],
                            Row(
                              crossAxisAlignment: CrossAxisAlignment.center,
                              children: [
                                Expanded(
                                  child: TextField(
                                    controller: draft,
                                    readOnly: attaching || uncertain != null,
                                    minLines: 1,
                                    maxLines: 4,
                                    maxLength: Wire.textLimit,
                                    decoration: InputDecoration(
                                      hintText: tr(
                                        context,
                                        '下一步要做什么？',
                                        'What should happen next?',
                                      ),
                                      counterText: '',
                                      fillColor: scheme.surfaceContainerHighest,
                                      filled: true,
                                      border: OutlineInputBorder(
                                        borderSide: BorderSide.none,
                                        borderRadius: BorderRadius.all(
                                          Radius.circular(18),
                                        ),
                                      ),
                                      enabledBorder: OutlineInputBorder(
                                        borderRadius: BorderRadius.all(
                                          Radius.circular(18),
                                        ),
                                        borderSide: BorderSide.none,
                                      ),
                                      focusedBorder: OutlineInputBorder(
                                        borderRadius: BorderRadius.all(
                                          Radius.circular(18),
                                        ),
                                        borderSide: BorderSide(
                                          color: scheme.primary,
                                          width: 1.5,
                                        ),
                                      ),
                                      contentPadding:
                                          const EdgeInsets.symmetric(
                                            horizontal: 14,
                                            vertical: 9,
                                          ),
                                      hintStyle: TextStyle(
                                        color: scheme.onSurfaceVariant,
                                      ),
                                    ),
                                  ),
                                ),
                                const SizedBox(width: 4),
                                Tooltip(
                                  message: draft.text.trim().isEmpty
                                      ? tr(context, '添加附件', 'Attach file')
                                      : uncertain != null
                                      ? tr(context, '重试', 'Retry')
                                      : sending
                                      ? tr(context, '提交中', 'Sending')
                                      : state == 'running'
                                      ? tr(context, '排队', 'Queue')
                                      : tr(context, '发送', 'Send'),
                                  child: IconButton(
                                    onPressed:
                                        !available ||
                                            attaching ||
                                            (draft.text.trim().isNotEmpty &&
                                                (state == 'loading' ||
                                                    state == 'offline'))
                                        ? null
                                        : draft.text.trim().isEmpty
                                        ? pickAttachments
                                        : submit,
                                    style: actionButtonStyle(scheme),
                                    icon: sending
                                        ? const SizedBox.square(
                                            dimension: 17,
                                            child: CircularProgressIndicator(
                                              strokeWidth: 2,
                                            ),
                                          )
                                        : attaching
                                        ? SizedBox.square(
                                            dimension: 17,
                                            child: CircularProgressIndicator(
                                              strokeWidth: 2,
                                              value: attachmentProgress,
                                            ),
                                          )
                                        : Icon(
                                            draft.text.trim().isEmpty
                                                ? Icons.add_rounded
                                                : Icons.arrow_upward_rounded,
                                            size: 20,
                                          ),
                                  ),
                                ),
                              ],
                            ),
                          ],
                        ),
                      ),
                    ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
