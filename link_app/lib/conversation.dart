import 'dart:async';

import 'package:flutter/material.dart';

import 'identity.dart';
import 'messages.dart';
import 'session.dart';
import 'threads.dart';
import 'ui.dart';
import 'wire.dart';

export 'messages.dart' show CasePage;

void openConversation(
  BuildContext context,
  NodeSession session,
  String peer, {
  Json? focus,
  String? initialThread,
}) {
  final pending = session.outstanding(peer)?['threadId'];
  if (pending != null && pending != (initialThread ?? focus?['threadId'])) {
    notice(context, '已打开上次发送结果未知的会话，请先核对。');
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
  final skill = TextEditingController();
  final keyboard = FocusNode();
  final timeline = ScrollController();
  bool task = false, sending = false, loading = false;
  Json? reply;
  String? threadId;
  History? thread;
  late final String identity = node.address;
  bool get member =>
      node.address == identity && node.conversations.contains(peer);
  int revision = -1, generation = 0;
  bool get threaded => node.supportsThreads && !peer.startsWith('#');

  @override
  void initState() {
    super.initState();
    final event = widget.focus;
    if (threaded) {
      threadId =
          widget.initialThread ??
          event?['threadId'] ??
          node.draftThreads(peer).lastOrNull ??
          node.history[peer]?.events.lastOrNull?['threadId'] ??
          newThreadId();
      thread = cachedHistory();
    }
    restoreDraft();
    if (event?['kind'] == 'question' &&
        node.canDraft &&
        message.text.isEmpty &&
        !task) {
      reply = event;
    }
    node.addListener(changed);
    changed();
  }

  History cachedHistory() {
    final current = node.history[peer];
    return History(
      current?.events.where((e) => e['threadId'] == threadId).toList() ?? [],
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
    final empty = message.text.isEmpty && (!task || skill.text.isEmpty);
    node.keepDraft(
      peer,
      threadId,
      empty
          ? null
          : (
              text: message.text,
              capability: task ? skill.text : null,
              reply: reply,
            ),
    );
  }

  void restoreDraft() {
    final draft = node.draft(peer, threadId);
    message.text = draft?.text ?? '';
    skill.text = draft?.capability ?? '';
    task = draft?.capability != null;
    reply = draft?.reply;
  }

  @override
  void dispose() {
    node.removeListener(changed);
    message.dispose();
    skill.dispose();
    timeline.dispose();
    keyboard.dispose();
    super.dispose();
  }

  // Keep the home inbox across all threads. Only the open conversation loads
  // its own history, with an independent cursor and protection from late pages.
  void changed() {
    if (!member) {
      generation++;
      if (threadId != null ||
          reply != null ||
          message.text.isNotEmpty ||
          task) {
        thread = null;
        threadId = null;
        reply = null;
        task = false;
        message.clear();
        skill.clear();
      }
      return;
    }
    if (!threaded || !node.online || node.revision == revision) return;
    revision = node.revision;
    threadId ??=
        node.history[peer]?.events.lastOrNull?['threadId'] ?? newThreadId();
    unawaited(loadThread());
  }

  Future<void> loadThread({bool older = false}) async {
    final ticket = ++generation;
    try {
      final page = await node.readThread(
        peer,
        threadId!,
        before: older ? thread?.before : null,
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

  Future<void> chooseThread({bool fresh = false}) async {
    if (!member || sending || node.outstanding(peer) != null) return;
    saveDraft();
    // A modal sheet restores the previous focus when popped. Leave the
    // keyboard closed when browsing history, including from a task field.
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

  void answer(Json event) {
    if (threaded && event['threadId'] != threadId) {
      saveDraft();
      threadId = event['threadId'];
      thread = cachedHistory();
      restoreDraft();
      unawaited(loadThread());
    }
    setState(() {
      reply = event;
      task = false;
    });
    keyboard.requestFocus();
  }

  Future<void> resolveTask(Json task, bool complete) async {
    String text = '';
    final ok = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(complete ? '提交任务结果' : '取消任务？'),
        content: complete
            ? TextField(
                minLines: 2,
                maxLines: 5,
                maxLength: Wire.textLimit,
                onChanged: (v) => text = v.trim(),
                decoration: InputDecoration(labelText: '发给 $peer'),
              )
            : const Text('已发生的外部操作不会自动撤销。'),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: const Text('返回'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('确定'),
          ),
        ],
      ),
    );
    if (!mounted || ok != true) return;
    if (complete && text.isEmpty) return notice(context, '请填写处理结果');
    try {
      await node.manage('task', {
        'name': node.actor,
        'taskId': task['taskId'],
        'version': task['version'],
        'action': complete ? 'complete' : 'cancel',
        if (complete) 'text': text,
      });
    } catch (e) {
      if (mounted) notice(context, e);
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
          capability: task ? skill.text.trim() : null,
          threadId: threadId,
          reply: reply,
        );
      }
      if (member) node.keepDraft(peer, threadId, null);
      if (!mounted || !member) return;
      message.clear();
      if (timeline.hasClients) {
        unawaited(
          timeline.animateTo(
            0,
            duration: const Duration(milliseconds: 180),
            curve: Curves.easeOut,
          ),
        );
      }
      skill.clear();
      reply = null;
      task = false;
    } catch (e) {
      if (mounted) notice(context, e);
    } finally {
      if (mounted) setState(() => sending = false);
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

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: node,
    builder: (context, _) {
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
          ? '会话不可用'
          : !node.online
          ? '离线'
          : !node.writable
          ? '只读'
          : localChat == true
          ? '自动回复'
          : localChat == false
          ? '自动回复已关'
          : '';
      return PopScope(
        canPop: !sending,
        onPopInvokedWithResult: (popped, _) {
          if (popped) {
            saveDraft();
          } else if (sending) {
            notice(context, '正在发送，请稍候');
          }
        },
        child: Scaffold(
          appBar: AppBar(
            backgroundColor: Colors.white,
            titleSpacing: 0,
            title: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  peer,
                  style: const TextStyle(fontSize: 18),
                  overflow: TextOverflow.ellipsis,
                ),
                Text(
                  ['发自 $identity', if (suffix.isNotEmpty) suffix].join(' · '),
                  style: const TextStyle(
                    fontSize: 12,
                    color: muted,
                    fontWeight: FontWeight.w400,
                  ),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
              ],
            ),
            actions: [
              IconButton(
                onPressed: node.connecting ? null : node.refresh,
                icon: Icon(
                  node.online
                      ? Icons.refresh_rounded
                      : Icons.cloud_off_outlined,
                ),
                tooltip: node.online ? '刷新' : '重新连接',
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
                    if (!enabled)
                      Padding(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 15,
                          vertical: 6,
                        ),
                        child: Text(
                          !member
                              ? '该会话已不可见'
                              : !drafting
                              ? '当前设备只读，无法发送消息'
                              : '节点离线，可以先写草稿，连接后手动发送。',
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
                                  threaded ? '开始新会话' : '开始聊天',
                                  localChat == false
                                      ? '对方未开启自动回复，消息会保存在收件箱。'
                                      : threaded
                                      ? '发送第一条消息后，后续对话会保存在这里。'
                                      : '在下方输入消息。',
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
                                              loading ? '加载中…' : '查看更早的消息',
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
                                          (event['kind'] != 'message' ||
                                              event['caseId'] != null ||
                                              peer.startsWith('#'))
                                      ? () => answer(event)
                                      : null,
                                  onCase: event['caseId'] == null
                                      ? null
                                      : () => showCase(event['caseId']),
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
                              const Text(
                                '上次提交结果未知，请先核对会话。重试会沿用原请求编号。',
                                style: TextStyle(color: amber),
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
                                    child: const Text('停止重试'),
                                  ),
                                  FilledButton(
                                    onPressed: enabled && !sending
                                        ? () => submit(retry: true)
                                        : null,
                                    child: const Text('重试原请求'),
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
    color: Colors.white,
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
                    '回复 ${event['sender']} · ${event['text']}',
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
                IconButton(
                  onPressed: editable
                      ? () => setState(() => reply = null)
                      : null,
                  icon: const Icon(Icons.close),
                  tooltip: '取消回复',
                ),
              ],
            ),
          if (task)
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: TextField(
                controller: skill,
                enabled: editable,
                autocorrect: false,
                decoration: const InputDecoration(
                  isDense: true,
                  labelText: '任务能力名',
                  hintText: '例如 review 或 ops.inspect',
                ),
              ),
            ),
          Row(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              if (!peer.startsWith('#') && reply == null)
                IconButton(
                  icon: Icon(
                    task ? Icons.chat_bubble_outline : Icons.add_task_rounded,
                    color: teal,
                  ),
                  tooltip: task ? '改发消息' : '发起任务',
                  onPressed: !editable
                      ? null
                      : () => setState(() => task = !task),
                ),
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
                        ? '请先核对发送结果'
                        : !editable && !sending
                        ? '只读会话'
                        : task
                        ? '说明任务目标'
                        : !node.online
                        ? '写草稿…'
                        : reply != null
                        ? '输入回复…'
                        : '输入消息…',
                    filled: true,
                    fillColor: mist,
                    contentPadding: const EdgeInsets.symmetric(
                      horizontal: 14,
                      vertical: 14,
                    ),
                    enabledBorder: OutlineInputBorder(
                      borderRadius: BorderRadius.circular(20),
                      borderSide: BorderSide.none,
                    ),
                  ),
                ),
              ),
              const SizedBox(width: 8),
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
                    : Text(task ? '提交任务' : '发送'),
              ),
            ],
          ),
        ],
      ),
    ),
  );
}
