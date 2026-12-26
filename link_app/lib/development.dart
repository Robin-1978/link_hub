import 'dart:async';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:file_picker/file_picker.dart';

import 'identity.dart';
import 'markup.dart';
import 'project_prompt.dart';
import 'session.dart';
import 'ui.dart';
import 'wire.dart';

String agentName(String name) => switch (name) {
  'codex' => 'Codex',
  'opencode' => 'OpenCode',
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
  int revision = 0;
  int refreshToken = 0;
  int nodeRevision = -1;
  int nodeChangeSignal = -1;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    node.addListener(changed);
    final cached = node.cachedDevelopment(share);
    if (cached != null) {
      state = cached['state'] ?? 'idle';
      queued = cached['queued'] as int? ?? 0;
      unavailableReason = cached['reason'] as String?;
      entries = (cached['messages'] as List? ?? const []).cast<Json>();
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
    timer?.cancel();
    refreshToken++;
    draft.dispose();
    super.dispose();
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
      if (a[i]['role'] != b[i]['role'] ||
          a[i]['text'] != b[i]['text'] ||
          a[i]['clientRequestId'] != b[i]['clientRequestId'] ||
          a[i]['origin'] != b[i]['origin'] ||
          a[i]['delivery'] != b[i]['delivery']) {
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
          if (pendingId != null) 'clientRequestId': pendingId,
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
      if (id != null && (serverIds.contains(id) || messageIds.contains(id)))
        continue;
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

  bool _isPrefix(List<Json> prefix, List<Json> full) {
    if (prefix.length > full.length) return false;
    for (var i = 0; i < prefix.length; i++) {
      final prefixId = _requestId(prefix[i]);
      final fullId = _requestId(full[i]);
      // A local app row and a native row with the same text are not the same
      // prefix when their request identities differ.  Treating them as a
      // prefix preserved the old local row and rendered both copies.
      if ((prefixId != null || fullId != null) && prefixId != fullId) {
        return false;
      }
      if (prefix[i]['role'] != full[i]['role'] ||
          prefix[i]['text'] is! String ||
          full[i]['text'] is! String ||
          !(full[i]['text'] == prefix[i]['text'] ||
              (full[i]['text'] as String).startsWith(
                prefix[i]['text'] as String,
              ))) {
        return false;
      }
    }
    return true;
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
      final reply = await node.project(share, allowCachedShare: true);
      if (!mounted || !known || token != refreshToken) return;
      final fetched = _deduplicateMessages(
        _markLocalMessages((reply['messages'] as List).cast<Json>()),
      );
      final previous = _deduplicateMessages(entries);
      // A model lookup and a snapshot notification can race with a live
      // native turn. Never let an older or empty page erase output already
      // shown in this open conversation.
      final next =
          fetched.isEmpty && previous.isNotEmpty || _isPrefix(fetched, previous)
          ? previous
          : fetched;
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
              // refresh() only rebuilds when the snapshot differs, so it does
              // not cause the visible polling flicker from the old client.
              ? const Duration(seconds: 5)
              : const Duration(seconds: 20);
          timer = Timer(fallback, refresh);
        }
      }
    }
  }

  void exitToWorkbench() {
    if (sending || interrupting) {
      notice(context, '当前操作正在提交，请稍候');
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
              ? '已排队，当前工作完成后继续'
              : '指令已提交，等待进度';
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
            result['reason'] as String? ?? '电脑上的 $agent 暂时无法连接，指令未提交',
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
    setState(() => attaching = true);
    try {
      final uploaded = <Json>[];
      for (final file in picked) {
        if (file.path == null) throw const LinkError('无法读取所选文件');
        uploaded.add(await node.uploadAttachment(File(file.path!)));
      }
      if (mounted) {
        setState(
          () => pendingAttachments = [...pendingAttachments, ...uploaded],
        );
      }
    } catch (error) {
      if (mounted) notice(context, error);
    } finally {
      if (mounted) setState(() => attaching = false);
    }
  }

  Future<void> interrupt() async {
    if (interrupting || !known || !node.canSend) return;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('停止当前运行？'),
        content: Text(
          queued > 0
              ? '当前 turn 会停止，已有 $queued 条排队指令保留，并从第一条继续。'
              : '当前 turn 会停止，已产生的文件修改会保留。',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('取消'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: Text(queued > 0 ? '停止并继续队列' : '停止当前'),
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
          'continued' => '已停止当前，已启动排队队列（共 $nextQueued 条）',
          'interrupted' => '当前运行已停止，已产生的修改保留',
          'idle' => '当前没有正在运行的指令',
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
    return '会话模型';
  }

  String get chosenEffortLabel => selectedEffort ?? '默认强度';

  String toolPreview(String text) {
    final split = text.indexOf('\n\n');
    final head = split < 0 ? text : text.substring(0, split);
    final output = split < 0 ? '' : text.substring(split + 2).trim();
    if (output.isEmpty) return text;
    final excerpt = output.length <= 360
        ? output
        : '${output.substring(0, 360)}…';
    return '$head\n\n$excerpt\n\n输出较长，点击展开完整结果';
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
            const ListTile(
              title: Text('选择模型'),
              subtitle: Text('不选择时沿用原生会话当前模型，只影响下一条指令。'),
            ),
            ListTile(
              leading: const Icon(Icons.auto_awesome_outlined),
              title: const Text('沿用会话模型'),
              subtitle: Text(currentModel ?? '由 Codex 或 OpenCode 决定'),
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
              const Padding(
                padding: EdgeInsets.all(20),
                child: Text('当前客户端没有返回可切换的模型，将继续使用会话默认模型。'),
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
      notice(context, '当前模型没有可选的推理强度');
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
              title: const Text('推理强度'),
              subtitle: Text(model == null ? '当前模型' : modelLabel(model)),
            ),
            ListTile(
              title: const Text('默认'),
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
        ? '已停止分享'
        : node.connecting
        ? '正在同步'
        : !node.online
        ? '电脑离线'
        : switch (state) {
            'idle' => '可以继续',
            'waiting' =>
              prompt == null ? (queued > 0 ? '排队中（$queued）' : '请查看电脑') : '等你确认',
            'running' => '正在开发',
            'failed' => '上一轮未完成',
            'offline' => '$agent 未就绪',
            _ => '正在连接',
          };
    final reason = !node.online
        ? '电脑离线，连接恢复后会自动读取最新进度。'
        : unavailableReason ?? '$agent 尚未就绪，请先在电脑上启动并登录原生客户端。';
    final canStop =
        available &&
        prompt == null &&
        (state == 'running' || state == 'waiting');
    return PopScope(
      canPop: !sending && !interrupting,
      child: Scaffold(
        appBar: AppBar(
          title: Text(widget.share['title'], overflow: TextOverflow.ellipsis),
          actions: [
            IconButton(
              onPressed: node.connecting ? null : () => refresh(force: true),
              icon: manualRefreshing || node.connecting
                  ? const SizedBox.square(
                      dimension: 18,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  : const Icon(Icons.refresh_rounded),
              tooltip: '重新读取最新进度',
            ),
            IconButton(
              onPressed: sending || interrupting ? null : exitToWorkbench,
              icon: const Icon(Icons.dashboard_outlined),
              tooltip: '回到工作台',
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
                          child: Row(
                            children: [
                              Flexible(
                                flex: 5,
                                child: Text(
                                  '$agent · ${node.label}',
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                  style: const TextStyle(
                                    fontSize: 14,
                                    fontWeight: FontWeight.w700,
                                  ),
                                ),
                              ),
                              const SizedBox(width: 4),
                              Flexible(
                                flex: 4,
                                child: Tooltip(
                                  message: selectedModel == null
                                      ? '沿用会话模型'
                                      : '本次使用 $chosenModelLabel',
                                  child: TextButton.icon(
                                    onPressed: available && !loadingModels
                                        ? chooseModel
                                        : null,
                                    style: TextButton.styleFrom(
                                      padding: const EdgeInsets.symmetric(
                                        horizontal: 0,
                                        vertical: 0,
                                      ),
                                      minimumSize: Size.zero,
                                      tapTargetSize:
                                          MaterialTapTargetSize.shrinkWrap,
                                      alignment: Alignment.centerLeft,
                                    ),
                                    icon: loadingModels
                                        ? const SizedBox(
                                            width: 14,
                                            height: 14,
                                            child: CircularProgressIndicator(
                                              strokeWidth: 2,
                                            ),
                                          )
                                        : const Icon(
                                            Icons.tune_rounded,
                                            size: 15,
                                          ),
                                    label: Text(
                                      chosenModelLabel,
                                      maxLines: 1,
                                      overflow: TextOverflow.ellipsis,
                                      style: const TextStyle(fontSize: 12),
                                    ),
                                  ),
                                ),
                              ),
                              const SizedBox(width: 4),
                              Flexible(
                                flex: 3,
                                child: Tooltip(
                                  message: '下一条指令的推理强度',
                                  child: TextButton.icon(
                                    onPressed: available && !loadingModels
                                        ? chooseEffort
                                        : null,
                                    style: TextButton.styleFrom(
                                      padding: const EdgeInsets.symmetric(
                                        horizontal: 0,
                                        vertical: 0,
                                      ),
                                      minimumSize: Size.zero,
                                      tapTargetSize:
                                          MaterialTapTargetSize.shrinkWrap,
                                      alignment: Alignment.centerLeft,
                                    ),
                                    icon: const Icon(
                                      Icons.speed_outlined,
                                      size: 15,
                                    ),
                                    label: Text(
                                      chosenEffortLabel,
                                      maxLines: 1,
                                      overflow: TextOverflow.ellipsis,
                                      style: const TextStyle(fontSize: 12),
                                    ),
                                  ),
                                ),
                              ),
                            ],
                          ),
                        ),
                        if (canStop)
                          Tooltip(
                            message: queued > 0 ? '停止当前，继续队列' : '停止当前运行',
                            child: IconButton(
                              onPressed: interrupting || sending
                                  ? null
                                  : interrupt,
                              style: IconButton.styleFrom(
                                foregroundColor: amber,
                                backgroundColor: amber.withValues(alpha: .1),
                                side: BorderSide(
                                  color: amber.withValues(alpha: .5),
                                ),
                              ),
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
                          color:
                              state == 'offline' ||
                                  !available ||
                                  state == 'waiting'
                              ? amber
                              : teal,
                        ),
                      ],
                    ),
                  ),
                  if (state == 'offline' && known)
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
                  if (waiting.isNotEmpty)
                    Card(
                      margin: const EdgeInsets.fromLTRB(14, 0, 14, 6),
                      elevation: 0,
                      color: scheme.tertiaryContainer,
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(14),
                        side: BorderSide(color: amber.withValues(alpha: .25)),
                      ),
                      child: ExpansionTile(
                        leading: const Icon(Icons.queue_rounded, color: amber),
                        title: Text('等待中的指令（${waiting.length}）'),
                        subtitle: const Text('原生 Agent 确认后移入上方会话记录'),
                        initiallyExpanded: true,
                        children: [
                          for (var i = 0; i < waiting.length; i++)
                            ListTile(
                              dense: true,
                              leading: CircleAvatar(
                                radius: 12,
                                child: Text('${i + 1}'),
                              ),
                              title: Text(
                                waiting[i]['text'] as String? ?? '未命名指令',
                                maxLines: 3,
                                overflow: TextOverflow.ellipsis,
                                style: const TextStyle(fontSize: 13),
                              ),
                              subtitle: Text(switch (waiting[i]['delivery']) {
                                'sending' => '正在发送到原生 Agent',
                                'accepted' => '原生已接受，等待会话同步',
                                'queued' => '原生队列中',
                                'unknown' => '提交结果待核对',
                                _ => '等待会话确认',
                              }, style: const TextStyle(fontSize: 11)),
                            ),
                        ],
                      ),
                    ),
                  Expanded(
                    child: entries.isEmpty
                        ? Center(
                            child: SingleChildScrollView(
                              child: Hint(
                                Icons.terminal_rounded,
                                '继续开发',
                                state == 'offline'
                                    ? reason
                                    : '描述下一步要做的事，$agent 会在这台电脑的原会话中继续。这里显示分享后的进度。',
                              ),
                            ),
                          )
                        : ListView.builder(
                            reverse: true,
                            keyboardDismissBehavior:
                                ScrollViewKeyboardDismissBehavior.onDrag,
                            padding: const EdgeInsets.all(16),
                            itemCount: entries.length,
                            itemBuilder: (context, i) {
                              final e = entries[entries.length - 1 - i];
                              final own =
                                  e['role'] == 'user' &&
                                  e['origin'] != 'native';
                              final intermediate =
                                  !own && e['role'] != 'assistant';
                              final role = e['role'];
                              final text = e['text'] as String? ?? '';
                              final collapsible =
                                  role == 'tool' && text.length > 900;
                              final collapsed =
                                  collapsible && !expandedTools.contains(text);
                              final displayText = collapsed
                                  ? toolPreview(text)
                                  : text;
                              final label = role == 'user'
                                  ? (own ? '你' : '原生会话')
                                  : role == 'assistant'
                                  ? agent
                                  : role == 'tool'
                                  ? '执行过程'
                                  : '进度';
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
                              return Align(
                                alignment: intermediate
                                    ? Alignment.center
                                    : own
                                    ? Alignment.centerRight
                                    : Alignment.centerLeft,
                                child: FractionallySizedBox(
                                  widthFactor: intermediate ? 1 : .92,
                                  child: Align(
                                    alignment: intermediate
                                        ? Alignment.center
                                        : own
                                        ? Alignment.centerRight
                                        : Alignment.centerLeft,
                                    child: Container(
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
                                        crossAxisAlignment:
                                            CrossAxisAlignment.start,
                                        children: [
                                          Row(
                                            children: [
                                              Icon(
                                                icon,
                                                size: 16,
                                                color: accent,
                                              ),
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
                                                      ? Icons
                                                            .unfold_more_rounded
                                                      : Icons
                                                            .unfold_less_rounded,
                                                  size: 17,
                                                ),
                                                label: Text(
                                                  collapsed ? '展开完整结果' : '收起结果',
                                                ),
                                              ),
                                            ),
                                        ],
                                      ),
                                    ),
                                  ),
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
                            ? '允许这次操作吗？'
                            : '$agent 有问题想问你',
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
                        child: const Text('查看'),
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
                      title: const Text('提交结果待核对，请先查看进度。'),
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
                        child: const Text('清除'),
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
                            Text(
                              '开发指令可修改项目文件、运行命令',
                              style: TextStyle(
                                fontSize: 12,
                                color: scheme.onSurfaceVariant,
                              ),
                            ),
                            const SizedBox(height: 6),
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
                                      hintText: '下一步要做什么？',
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
                                      hintStyle: TextStyle(
                                        color: scheme.onSurfaceVariant,
                                      ),
                                    ),
                                  ),
                                ),
                                const SizedBox(width: 4),
                                IconButton(
                                  onPressed: !available || attaching
                                      ? null
                                      : pickAttachments,
                                  style: IconButton.styleFrom(
                                    padding: const EdgeInsets.all(4),
                                    minimumSize: const Size(32, 40),
                                    tapTargetSize:
                                        MaterialTapTargetSize.shrinkWrap,
                                    visualDensity: VisualDensity.compact,
                                  ),
                                  tooltip: '添加附件',
                                  icon: attaching
                                      ? const SizedBox.square(
                                          dimension: 20,
                                          child: CircularProgressIndicator(
                                            strokeWidth: 2,
                                          ),
                                        )
                                      : const Icon(Icons.attach_file_rounded),
                                ),
                                const SizedBox(width: 6),
                                Tooltip(
                                  message: uncertain != null
                                      ? '重试'
                                      : sending
                                      ? '提交中'
                                      : state == 'running'
                                      ? '排队'
                                      : '发送',
                                  child: IconButton.filled(
                                    onPressed:
                                        !available ||
                                            attaching ||
                                            state == 'loading' ||
                                            state == 'offline'
                                        ? null
                                        : submit,
                                    icon: sending
                                        ? const SizedBox.square(
                                            dimension: 18,
                                            child: CircularProgressIndicator(
                                              strokeWidth: 2,
                                            ),
                                          )
                                        : Icon(
                                            uncertain != null
                                                ? Icons.refresh_rounded
                                                : state == 'running'
                                                ? Icons.queue_play_next_rounded
                                                : Icons.send_rounded,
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
