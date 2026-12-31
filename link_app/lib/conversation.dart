import 'dart:async';
import 'dart:io';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';

import 'identity.dart';
import 'localization.dart';
import 'messages.dart';
import 'session.dart';
import 'threads.dart';
import 'ui.dart';
import 'wire.dart';
import 'work.dart';

export 'messages.dart' show CasePage;

void openConversation(
  BuildContext context,
  NodeSession session,
  String peer, {
  Json? focus,
  String? initialThread,
}) {
  final pending = session.outstanding(peer)?['threadId'];
  final focusThread = focus == null ? null : workOf(focus)['threadId'];
  if (pending != null && pending != (initialThread ?? focusThread)) {
    notice(
      context,
      tr(
        context,
        '已打开上次发送结果未知的会话，请先核对。',
        'This conversation has an unknown previous send result. Review it first.',
      ),
    );
    focus = null;
    initialThread = pending;
  }
  Navigator.of(context).push(
    MaterialPageRoute(
      builder: (_) => Conversation(
        session: session,
        peer: peer,
        focus: focus,
        initialThread: initialThread,
      ),
    ),
  );
}

class Conversation extends StatefulWidget {
  const Conversation({
    super.key,
    required this.session,
    required this.peer,
    this.focus,
    this.initialThread,
  });
  final NodeSession session;
  final String peer;
  final Json? focus;
  final String? initialThread;
  @override
  State<Conversation> createState() => _ConversationState();
}

class _ConversationState extends State<Conversation> {
  NodeSession get node => widget.session;
  String get peer => widget.peer;
  final message = TextEditingController();
  final keyboard = FocusNode();
  final timeline = ScrollController();
  bool sending = false, loading = false, refreshing = false, attaching = false;
  double? attachmentProgress;
  final downloadingAttachments = <String>{};
  final attachmentStatuses = <String, String>{};
  bool checkingHost = false;
  Json? hostSnapshot;
  Json? reply;
  String? threadId;
  History? thread;
  late final String identity = node.address;
  bool get member =>
      node.address == identity && node.conversations.contains(peer);
  int revision = -1, generation = 0;
  int changeSignal = -1;
  bool get threaded => node.supportsThreads && !peer.startsWith('#');

  @override
  void initState() {
    super.initState();
    final event = widget.focus;
    if (threaded) {
      threadId =
          widget.initialThread ??
          (event == null ? null : workOf(event)['threadId']) ??
          node.draftThreads(peer).lastOrNull ??
          (node.history[peer]?.events.lastOrNull == null
              ? null
              : workOf(node.history[peer]!.events.last)['threadId']) ??
          newThreadId();
      thread = cachedHistory();
    }
    restoreDraft();
    node.watchConversation(peer);
    // A direct inbox reply must complete the sender's wait_reply(eventId).
    // Replies to prior turns and one-way notifications remain ordinary chat.
    if (event != null &&
        event['sender'] == peer &&
        (workTypeOf(event) == 'input_required' ||
            (workTypeOf(event) == 'message' &&
                event['replyTo'] == null &&
                event['responsePolicy'] != 'none')) &&
        node.canDraft &&
        message.text.isEmpty) {
      reply = event;
    }
    node.addListener(changed);
    changed();
  }

  History cachedHistory() {
    final current = node.history[peer];
    return History(
      current?.events
              .where((e) => workOf(e)['threadId'] == threadId)
              .toList() ??
          [],
      current?.before,
    );
  }

  void saveDraft() {
    if (!member ||
        !node.canDraft ||
        sending ||
        node.outstanding(peer) != null) {
      return;
    }
    final empty = message.text.isEmpty;
    node.keepDraft(
      peer,
      threadId,
      empty ? null : (text: message.text, capability: null, reply: reply),
    );
  }

  void restoreDraft() {
    final draft = node.draft(peer, threadId);
    message.text = draft?.text ?? '';
    reply = draft?.reply;
  }

  @override
  void dispose() {
    node.removeListener(changed);
    message.dispose();
    timeline.dispose();
    keyboard.dispose();
    node.unwatchConversation(peer);
    super.dispose();
  }

  // Keep the home inbox across all threads. Only the open conversation loads
  // its own history, with an independent cursor and protection from late pages.
  void changed() {
    if (!member) {
      generation++;
      if (threadId != null || reply != null || message.text.isNotEmpty) {
        thread = null;
        threadId = null;
        reply = null;
        message.clear();
      }
      return;
    }
    final signaled = node.changeSignal != changeSignal;
    if (signaled) changeSignal = node.changeSignal;
    if (!node.online || (!signaled && node.revision == revision)) return;
    revision = node.revision;
    if (!threaded) {
      if (signaled) unawaited(refreshConversationFromNode());
      return;
    }
    threadId ??=
        (node.history[peer]?.events.lastOrNull == null
            ? null
            : workOf(node.history[peer]!.events.last)['threadId']) ??
        newThreadId();
    if (signaled) {
      unawaited(loadThread(fresh: true));
    } else {
      unawaited(loadThread());
    }
  }

  Future<void> loadThread({bool older = false, bool fresh = false}) async {
    final ticket = ++generation;
    try {
      final page = await node.readThread(
        peer,
        threadId!,
        before: older ? thread?.before : null,
        fresh: fresh,
      );
      if (!mounted || ticket != generation) return;
      setState(() {
        thread = older ? thread!.prepend(page) : page.refreshed(thread);
      });
    } catch (e) {
      if (mounted && ticket == generation) {
        setState(() => thread ??= History([], null));
        notice(context, e);
      }
    }
  }

  Future<void> refreshConversationFromNode() async {
    try {
      await node.refreshConversation(peer);
    } catch (e) {
      if (mounted) notice(context, e);
    }
  }

  Future<void> chooseThread({bool fresh = false}) async {
    if (!member || sending || node.outstanding(peer) != null) return;
    saveDraft();
    // A modal sheet restores the previous focus when popped. Leave the
    // keyboard closed when browsing history.
    if (!fresh) FocusManager.instance.primaryFocus?.unfocus();
    final id = fresh
        ? newThreadId()
        : await pickThread(context, node, peer, threadId);
    if (!mounted || !member || id == null || id == threadId) return;
    setState(() {
      generation++;
      threadId = id;
      thread = cachedHistory();
      restoreDraft();
    });
    if (node.online && !fresh) await loadThread();
    if (mounted && fresh) keyboard.requestFocus();
  }

  Future<void> showCase(String id) async {
    final event = await Navigator.of(
      context,
    ).push<Json>(MaterialPageRoute(builder: (_) => CasePage(node, id, peer)));
    if (!mounted || !member || event == null) return;
    if (event.isEmpty) {
      keyboard.requestFocus();
    } else {
      answer(event);
    }
  }

  Future<void> clearCurrentThread() async {
    final id = threadId;
    if (id == null || !node.canSend || node.admin == null) return;
    final confirm = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const LocalizedText(
          '删除这个 Link 会话？',
          english: 'Delete this Link conversation?',
        ),
        content: const LocalizedText(
          '只删除本机当前身份保存的 Link 消息。对方节点和 Codex/OpenCode 原生会话不会改变。',
          english:
              'Only Link messages saved for the current identity on this phone will be deleted. The peer Node and native Codex/OpenCode session will not change.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const LocalizedText('取消', english: 'Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const LocalizedText('删除', english: 'Delete'),
          ),
        ],
      ),
    );
    if (confirm != true || !mounted) return;
    try {
      final result = await node.clearConversation(peer, id);
      if (mounted) {
        notice(
          context,
          tr(
            context,
            '已删除 ${result['removed'] ?? 0} 条 Link 消息',
            'Deleted ${result['removed'] ?? 0} Link messages',
          ),
        );
        Navigator.pop(context, true);
      }
    } catch (e) {
      if (mounted) notice(context, e);
    }
  }

  void answer(Json event) {
    final eventThread = workOf(event)['threadId'];
    if (threaded && eventThread != threadId) {
      saveDraft();
      threadId = eventThread;
      thread = cachedHistory();
      restoreDraft();
      unawaited(loadThread());
    }
    setState(() {
      reply = event;
    });
    keyboard.requestFocus();
  }

  Future<void> resolveTask(Json task, bool complete) async {
    String text = '';
    final ok = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(
          tr(
            context,
            complete ? '提交任务结果' : '取消任务？',
            complete ? 'Submit task result' : 'Cancel task?',
          ),
        ),
        content: complete
            ? TextField(
                minLines: 2,
                maxLines: 5,
                maxLength: Wire.textLimit,
                onChanged: (v) => text = v.trim(),
                decoration: InputDecoration(
                  labelText: tr(context, '发给 $peer', 'Send to $peer'),
                ),
              )
            : const LocalizedText(
                '已发生的外部操作不会自动撤销。',
                english:
                    'External operations that already happened will not be undone automatically.',
              ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: const LocalizedText('返回', english: 'Back'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const LocalizedText('确定', english: 'Confirm'),
          ),
        ],
      ),
    );
    if (!mounted || ok != true) return;
    if (complete && text.isEmpty) {
      return notice(context, tr(context, '请填写处理结果', 'Enter a result first'));
    }
    try {
      await node.manage('task', {
        'name': node.actor,
        'taskId': task['taskId'],
        'version': task['version'],
        'action': complete ? 'complete' : 'cancel',
        if (complete) 'text': text,
      });
    } catch (e) {
      if (mounted) {
        notice(
          context,
          tr(
            context,
            '操作未确认，请刷新核对任务状态',
            'Action not confirmed. Refresh to check the task.',
          ),
        );
        await refreshConversation();
      }
    }
  }

  Future<void> submit({bool retry = false}) async {
    if (sending || !node.canSend || !member) return;
    setState(() => sending = true);
    try {
      if (retry) {
        await node.retry(peer);
      } else {
        if (threaded) threadId ??= newThreadId();
        await node.send(
          peer,
          message.text.trim(),
          threadId: threadId,
          reply: reply,
        );
        // The send acknowledgement only confirms receipt by the Node. Pull
        // the new event before returning to the conversation list so its
        // preview and session count are current even if the change
        // notification arrives a moment later.
        if (node.online) await node.refresh();
      }
      if (member) node.keepDraft(peer, threadId, null);
      if (!mounted || !member) return;
      message.clear();
      // A successful send leaves the input focused on some Android IMEs even
      // after the keyboard has been dismissed. Clear that focus so the next
      // system Back action returns to the conversation list instead of being
      // consumed by the hidden editor.
      keyboard.unfocus();
      if (timeline.hasClients) {
        unawaited(
          timeline.animateTo(
            0,
            duration: const Duration(milliseconds: 180),
            curve: Curves.easeOut,
          ),
        );
      }
      reply = null;
    } catch (e) {
      if (mounted) notice(context, e);
    } finally {
      if (mounted) setState(() => sending = false);
    }
  }

  Future<void> pickAttachments() async {
    if (!node.canSend || !member || sending || attaching) return;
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
      final attachments = <Json>[];
      for (var i = 0; i < picked.length; i++) {
        final file = picked[i];
        final path = file.path;
        if (path == null) throw const LinkError('无法读取所选文件');
        attachments.add(
          await node.uploadAttachment(
            File(path),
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
      if (threaded) threadId ??= newThreadId();
      final names = attachments.map((a) => a['name']).join('、');
      await node.send(
        peer,
        message.text.trim().isEmpty ? '发送附件：$names' : message.text.trim(),
        threadId: threadId,
        reply: reply,
        attachments: attachments,
      );
      if (node.online) await node.refresh();
      if (!mounted || !member) return;
      message.clear();
      reply = null;
      node.keepDraft(peer, threadId, null);
      notice(context, tr(context, '附件已发送', 'Attachment sent'));
    } catch (e) {
      if (mounted) notice(context, e);
    } finally {
      if (mounted) {
        setState(() {
          attaching = false;
          attachmentProgress = null;
        });
      }
    }
  }

  Future<void> downloadAttachment(Json attachment) async {
    final id = attachment['id'] as String?;
    if (id == null || downloadingAttachments.contains(id)) return;
    if (mounted) {
      setState(() {
        downloadingAttachments.add(id);
        attachmentStatuses[id] = '正在保存…';
      });
    }
    try {
      final location = await node.downloadAttachment(
        attachment,
        onProgress: (done, total) {
          if (!mounted || total <= 0) return;
          setState(
            () => attachmentStatuses[id] = '正在保存 ${done * 100 ~/ total}%',
          );
        },
      );
      if (mounted) {
        setState(() => attachmentStatuses[id] = '已保存到 $location');
      }
    } catch (e) {
      if (mounted) {
        setState(() => attachmentStatuses[id] = '保存失败：$e');
      }
    } finally {
      if (mounted) setState(() => downloadingAttachments.remove(id));
    }
  }

  Future<void> openAttachment(Json attachment) async {
    try {
      await node.openAttachment(attachment);
    } catch (e) {
      if (mounted) notice(context, e);
    }
  }

  Future<void> previewAttachment(Json attachment) async {
    final mime = attachment['mime'] as String? ?? '';
    if (!mime.startsWith('image/')) {
      await downloadAttachment(attachment);
      return;
    }
    final id = attachment['id'] as String?;
    if (id == null || downloadingAttachments.contains(id)) return;
    setState(() {
      downloadingAttachments.add(id);
      attachmentStatuses[id] = '正在准备预览…';
    });
    try {
      final file = await node.ensureAttachmentFile(
        attachment,
        onProgress: (done, total) {
          if (!mounted || total <= 0) return;
          setState(
            () => attachmentStatuses[id] = '正在准备预览 ${done * 100 ~/ total}%',
          );
        },
      );
      if (!mounted) return;
      await showDialog<void>(
        context: context,
        builder: (context) => Dialog(
          child: SafeArea(
            child: InteractiveViewer(
              minScale: .5,
              maxScale: 4,
              child: Image.file(
                file,
                fit: BoxFit.contain,
                errorBuilder: (_, error, _) => Padding(
                  padding: const EdgeInsets.all(24),
                  child: Text(
                    tr(
                      context,
                      '无法预览图片：$error',
                      'Could not preview image: $error',
                    ),
                  ),
                ),
              ),
            ),
          ),
        ),
      );
      if (mounted) setState(() => attachmentStatuses[id] = '已准备预览');
    } catch (e) {
      if (mounted) setState(() => attachmentStatuses[id] = '保存失败：$e');
    } finally {
      if (mounted) setState(() => downloadingAttachments.remove(id));
    }
  }

  Future<void> more() async {
    setState(() => loading = true);
    try {
      if (threaded) {
        await loadThread(older: true);
      } else {
        await node.older(peer);
      }
    } catch (e) {
      if (mounted) notice(context, e);
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  Future<void> inspectHost() async {
    if (checkingHost || node.admin == null || !node.online) return;
    setState(() => checkingHost = true);
    try {
      final result = await node.systemSnapshot();
      if (mounted) setState(() => hostSnapshot = result);
    } catch (e) {
      if (mounted) notice(context, e);
    } finally {
      if (mounted) setState(() => checkingHost = false);
    }
  }

  Future<void> refreshConversation() async {
    if (node.connecting || refreshing) return;
    if (mounted) setState(() => refreshing = true);
    try {
      // SSE is the normal update path. A manual refresh should recover this
      // conversation directly instead of synchronizing every contact again.
      if (node.online) {
        await node.refreshConversation(peer);
      } else {
        await node.refresh();
      }
      if (mounted && member && threaded) await loadThread(fresh: true);
    } catch (e) {
      if (mounted) notice(context, e);
    } finally {
      if (mounted) setState(() => refreshing = false);
    }
  }

  String bytes(Object? value) {
    if (value is! num) return '—';
    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    var amount = value.toDouble();
    var index = 0;
    while (amount >= 1024 && index < units.length - 1) {
      amount /= 1024;
      index++;
    }
    return '${amount.toStringAsFixed(index == 0 ? 0 : 1)} ${units[index]}';
  }

  Widget hostCard(Json data) {
    final scheme = Theme.of(context).colorScheme;
    final memory = data['memory'] as Json?;
    final disk = data['disk'] as Json? ?? const <String, dynamic>{};
    final load = data['load'] as Json? ?? const <String, dynamic>{};
    final items = [
      ('CPU', '${data['cpuCount'] ?? '—'} ${tr(context, '核', 'cores')}'),
      (
        tr(context, '负载', 'Load'),
        load['one'] == null ? '—' : '${load['one']} / 1m',
      ),
      (
        tr(context, '内存', 'Memory'),
        memory == null
            ? tr(context, '不可用', 'Unavailable')
            : '${memory['usedPercent']}% · ${bytes(memory['availableBytes'])} ${tr(context, '可用', 'available')}',
      ),
      (
        tr(context, '磁盘', 'Disk'),
        '${disk['usedPercent'] ?? '—'}% · ${bytes(disk['freeBytes'])} ${tr(context, '可用', 'available')}',
      ),
    ];
    return Card(
      margin: const EdgeInsets.fromLTRB(14, 8, 14, 0),
      child: Padding(
        padding: const EdgeInsets.fromLTRB(14, 12, 14, 12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                const Icon(Icons.monitor_heart_outlined, color: teal, size: 19),
                const SizedBox(width: 8),
                LocalizedText(
                  '本机状态',
                  english: 'Host status',
                  style: const TextStyle(fontWeight: FontWeight.w700),
                ),
                const Spacer(),
                Text(
                  data['platform'] ?? '',
                  style: TextStyle(
                    color: scheme.onSurfaceVariant,
                    fontSize: 12,
                  ),
                ),
                IconButton(
                  onPressed: checkingHost ? null : inspectHost,
                  icon: const Icon(Icons.refresh_rounded, size: 18),
                  tooltip: tr(context, '刷新状态', 'Refresh status'),
                  visualDensity: VisualDensity.compact,
                ),
              ],
            ),
            Wrap(
              spacing: 18,
              runSpacing: 6,
              children: [
                for (final item in items)
                  Text(
                    '${item.$1}  ${item.$2}',
                    style: TextStyle(color: scheme.onSurfaceVariant),
                  ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: node,
    builder: (context, _) {
      final scheme = Theme.of(context).colorScheme;
      final page = !member
          ? null
          : threaded
          ? thread
          : node.history[peer];
      final events = page?.events ?? const <Json>[];
      if (events.isNotEmpty &&
          node.cache != null &&
          events.any((e) => !node.seen(peer, e))) {
        final visibleThread = threadId;
        WidgetsBinding.instance.addPostFrameCallback((_) {
          if (mounted &&
              member &&
              visibleThread == threadId &&
              ModalRoute.of(context)?.isCurrent == true &&
              WidgetsBinding.instance.lifecycleState ==
                  AppLifecycleState.resumed) {
            node.markRead(peer, events);
          }
        });
      }
      final enabled = node.canSend && member;
      final drafting = member && node.canDraft;
      final localChat = node.peers
          .where((p) => p['address'] == peer)
          .firstOrNull?['chatActive'];
      final pending = member ? node.outstanding(peer) : null;
      final active = member && !sending && pending == null;
      final title = threadTitle(events);
      final suffix = !member
          ? tr(context, '会话不可用', 'Session unavailable')
          : !node.online
          ? ''
          : [
              if (!node.writable) tr(context, '只读', 'Read-only'),
              if (localChat == true) tr(context, '自动回复', 'Auto-reply'),
              if (localChat == false) tr(context, '自动回复已关', 'Auto-reply off'),
            ].join(' · ');
      final pathText = node.online
          ? pathLabel(context, node.connectionPath)
          : tr(context, '离线', 'Offline');
      final pathIcon = !node.online
          ? Icons.cloud_off_outlined
          : node.connectionPath == 'P2P 直连'
          ? Icons.link_rounded
          : Icons.cloud_outlined;
      final pathColor = node.online ? teal : amber;
      return PopScope(
        canPop: !sending,
        onPopInvokedWithResult: (popped, _) {
          if (popped) {
            saveDraft();
          } else if (sending) {
            notice(
              context,
              tr(context, '正在发送，请稍候', 'Sending is still in progress'),
            );
          }
        },
        child: Scaffold(
          appBar: AppBar(
            backgroundColor: scheme.surface,
            titleSpacing: 0,
            title: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  peerLabel(peer),
                  style: const TextStyle(fontSize: 18),
                  overflow: TextOverflow.ellipsis,
                ),
                Row(
                  children: [
                    Expanded(
                      child: Text(
                        [
                          node.personal
                              ? node.label
                              : tr(context, '发自 $identity', 'From $identity'),
                          if (suffix.isNotEmpty) suffix,
                        ].join(' · '),
                        style: TextStyle(
                          fontSize: 12,
                          color: scheme.onSurfaceVariant,
                          fontWeight: FontWeight.w400,
                        ),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                    const SizedBox(width: 6),
                    Icon(pathIcon, size: 14, color: pathColor),
                    const SizedBox(width: 3),
                    Text(
                      pathText,
                      style: TextStyle(
                        fontSize: 12,
                        color: pathColor,
                        fontWeight: FontWeight.w500,
                      ),
                    ),
                  ],
                ),
              ],
            ),
            actions: [
              if (node.admin != null)
                IconButton(
                  onPressed: checkingHost ? null : inspectHost,
                  icon: checkingHost
                      ? const SizedBox.square(
                          dimension: 18,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Icon(Icons.monitor_heart_outlined),
                  tooltip: tr(context, '查看本机状态', 'View host status'),
                ),
              if (threaded && node.admin != null && node.canSend)
                IconButton(
                  onPressed: clearCurrentThread,
                  icon: const Icon(Icons.delete_outline_rounded),
                  tooltip: tr(
                    context,
                    '删除当前 Link 会话',
                    'Delete current Link conversation',
                  ),
                ),
              IconButton(
                onPressed: node.connecting || refreshing
                    ? null
                    : refreshConversation,
                icon: refreshing
                    ? const SizedBox.square(
                        dimension: 18,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : Icon(
                        node.online
                            ? Icons.refresh_rounded
                            : Icons.cloud_off_outlined,
                      ),
                tooltip: tr(
                  context,
                  node.online ? '刷新' : '重新连接',
                  node.online ? 'Refresh' : 'Reconnect',
                ),
              ),
            ],
            bottom: threaded
                ? TopicBar(
                    title: title,
                    choose: active ? chooseThread : null,
                    create: active && enabled && events.isNotEmpty
                        ? () => chooseThread(fresh: true)
                        : null,
                  )
                : null,
          ),
          body: SafeArea(
            child: Center(
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 760),
                child: Column(
                  children: [
                    if (hostSnapshot != null) hostCard(hostSnapshot!),
                    if (!enabled)
                      Padding(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 15,
                          vertical: 6,
                        ),
                        child: Text(
                          !member
                              ? tr(
                                  context,
                                  '该会话已不可见',
                                  'This conversation is no longer visible',
                                )
                              : !drafting
                              ? tr(
                                  context,
                                  '当前设备只读，无法发送消息',
                                  'This device is read-only and cannot send messages',
                                )
                              : tr(
                                  context,
                                  '节点离线，可以先写草稿，连接后手动发送。',
                                  'The Node is offline. You can write a draft and send it manually after reconnecting.',
                                ),
                          style: const TextStyle(color: amber, fontSize: 13),
                        ),
                      ),
                    Expanded(
                      child: member && threaded && page == null && node.online
                          ? const Center(child: CircularProgressIndicator())
                          : events.isEmpty && page?.before == null
                          ? Center(
                              child: SingleChildScrollView(
                                child: Hint(
                                  Icons.chat_bubble_outline_rounded,
                                  threaded
                                      ? tr(
                                          context,
                                          '开始新会话',
                                          'Start a new session',
                                        )
                                      : tr(context, '开始聊天', 'Start chatting'),
                                  localChat == false
                                      ? tr(
                                          context,
                                          '对方未开启自动回复，消息会保存在收件箱。',
                                          'Auto-reply is off on the other side. Messages will stay in the inbox.',
                                        )
                                      : threaded
                                      ? tr(
                                          context,
                                          '发送第一条消息后，后续对话会保存在这里。',
                                          'After the first message, the session will be kept here.',
                                        )
                                      : tr(
                                          context,
                                          '在下方输入消息。',
                                          'Enter a message below.',
                                        ),
                                ),
                              ),
                            )
                          : ListView.builder(
                              key: ValueKey(threadId),
                              controller: timeline,
                              reverse: true,
                              keyboardDismissBehavior:
                                  ScrollViewKeyboardDismissBehavior.onDrag,
                              padding: const EdgeInsets.symmetric(
                                vertical: 12,
                                horizontal: 14,
                              ),
                              itemCount: events.length + 1,
                              itemBuilder: (context, i) {
                                if (i == events.length) {
                                  return page?.before == null || !node.online
                                      ? const SizedBox.shrink()
                                      : Center(
                                          child: TextButton(
                                            onPressed: loading ? null : more,
                                            child: Text(
                                              tr(
                                                context,
                                                loading ? '加载中…' : '查看更早的消息',
                                                loading
                                                    ? 'Loading…'
                                                    : 'View earlier messages',
                                              ),
                                            ),
                                          ),
                                        );
                                }
                                final index = events.length - 1 - i;
                                final event = events[index];
                                final showTime =
                                    index == 0 ||
                                    (event['createdAt'] -
                                                events[index - 1]['createdAt'])
                                            .abs() >=
                                        300;
                                return MessageBubble(
                                  event,
                                  showTime: showTime,
                                  latest: i == 0,
                                  onTask: node.admin != null && enabled
                                      ? resolveTask
                                      : null,
                                  own: event['sender'] == node.address,
                                  onReply:
                                      enabled &&
                                          event['sender'] != identity &&
                                          !sending &&
                                          (workTypeOf(event) != 'message' ||
                                              event['caseId'] != null ||
                                              peer.startsWith('#'))
                                      ? () => answer(event)
                                      : null,
                                  onCase: event['caseId'] == null
                                      ? null
                                      : () =>
                                            showCase(event['caseId'] as String),
                                  onAttachment: downloadAttachment,
                                  onOpenAttachment: openAttachment,
                                  onPreviewAttachment: previewAttachment,
                                  downloadingAttachments:
                                      downloadingAttachments,
                                  attachmentStatuses: attachmentStatuses,
                                );
                              },
                            ),
                    ),
                    if (pending != null)
                      Card(
                        child: Padding(
                          padding: const EdgeInsets.all(12),
                          child: Column(
                            children: [
                              Text(
                                tr(
                                  context,
                                  '上次提交结果未知，请先核对会话。重试会沿用原请求编号。',
                                  'The previous send result is unknown. Review the conversation first. Retry keeps the original request ID.',
                                ),
                                style: const TextStyle(color: amber),
                              ),
                              Text(
                                pending['text'],
                                maxLines: 2,
                                overflow: TextOverflow.ellipsis,
                              ),
                              Wrap(
                                children: [
                                  TextButton(
                                    onPressed: sending
                                        ? null
                                        : () => node.discard(peer),
                                    child: const LocalizedText(
                                      '停止重试',
                                      english: 'Discard retry',
                                    ),
                                  ),
                                  FilledButton(
                                    onPressed: enabled && !sending
                                        ? () => submit(retry: true)
                                        : null,
                                    child: const LocalizedText(
                                      '重试原请求',
                                      english: 'Retry original request',
                                    ),
                                  ),
                                ],
                              ),
                            ],
                          ),
                        ),
                      ),
                    if (member)
                      _composer(
                        active && drafting,
                        enabled && active,
                        pending != null,
                      ),
                  ],
                ),
              ),
            ),
          ),
        ),
      );
    },
  );

  Widget _composer(bool editable, bool sendable, bool pending) => Material(
    color: Theme.of(context).colorScheme.surface,
    child: Padding(
      padding: const EdgeInsets.fromLTRB(12, 8, 12, 10),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (reply case final Json event)
            Row(
              children: [
                const Icon(Icons.reply, color: teal),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    tr(
                      context,
                      '回复 ${peerLabel(event['sender'])} · ${event['text']}',
                      'Reply to ${peerLabel(event['sender'])} · ${event['text']}',
                    ),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
                IconButton(
                  onPressed: editable
                      ? () => setState(() => reply = null)
                      : null,
                  icon: const Icon(Icons.close),
                  tooltip: tr(context, '取消回复', 'Cancel reply'),
                ),
              ],
            ),
          Row(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              Expanded(
                child: TextField(
                  controller: message,
                  focusNode: keyboard,
                  enabled: editable || sending,
                  readOnly: sending,
                  maxLines: 4,
                  minLines: 1,
                  maxLength: Wire.textLimit,
                  decoration: InputDecoration(
                    counterText: '',
                    isDense: true,
                    hintText: pending
                        ? tr(
                            context,
                            '请先核对发送结果',
                            'Review the send result first',
                          )
                        : !editable && !sending
                        ? tr(context, '只读会话', 'Read-only conversation')
                        : !node.online
                        ? tr(context, '写草稿…', 'Write a draft…')
                        : reply != null
                        ? tr(context, '输入回复…', 'Write a reply…')
                        : tr(context, '输入消息…', 'Write a message…'),
                    filled: true,
                    fillColor: Theme.of(
                      context,
                    ).colorScheme.surfaceContainerHighest,
                    hintStyle: TextStyle(
                      color: Theme.of(context).colorScheme.onSurfaceVariant,
                    ),
                    contentPadding: const EdgeInsets.symmetric(
                      horizontal: 14,
                      vertical: 14,
                    ),
                    enabledBorder: OutlineInputBorder(
                      borderRadius: BorderRadius.circular(20),
                      borderSide: BorderSide.none,
                    ),
                    focusedBorder: OutlineInputBorder(
                      borderRadius: BorderRadius.circular(20),
                      borderSide: BorderSide(
                        color: Theme.of(context).colorScheme.primary,
                        width: 1.5,
                      ),
                    ),
                  ),
                ),
              ),
              const SizedBox(width: 8),
              IconButton(
                onPressed: sendable && !attaching ? pickAttachments : null,
                icon: attaching
                    ? SizedBox.square(
                        dimension: 20,
                        child: CircularProgressIndicator(
                          strokeWidth: 2,
                          value: attachmentProgress,
                        ),
                      )
                    : const Icon(Icons.attach_file_rounded),
                tooltip: tr(context, '添加文件或图片', 'Attach file or image'),
              ),
              FilledButton(
                onPressed: sendable ? () => submit() : null,
                style: FilledButton.styleFrom(
                  minimumSize: const Size(60, 48),
                  padding: const EdgeInsets.symmetric(horizontal: 14),
                ),
                child: sending
                    ? const SizedBox.square(
                        dimension: 18,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : LocalizedText('发送', english: 'Send'),
              ),
            ],
          ),
        ],
      ),
    ),
  );
}
