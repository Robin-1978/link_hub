import 'dart:async';

import 'package:flutter/material.dart';

import 'identity.dart';
import 'session.dart';
import 'threads.dart';
import 'ui.dart';
import 'wire.dart';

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
          node.history[peer]?.events.lastOrNull?['threadId'];
      final visible = node.history[peer]?.events.where(
        (e) => e['threadId'] == threadId,
      );
      thread = History(visible?.toList() ?? [], null);
    }
    node.addListener(changed);
    changed();
    if (event != null && event['kind'] == 'question' && node.canSend) {
      reply = event;
    } else if (event?['caseId'] case final String id) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) showCase(id);
      });
    }
  }

  @override
  void dispose() {
    node.removeListener(changed);
    message.dispose();
    skill.dispose();
    keyboard.dispose();
    super.dispose();
  }

  // Keep the home inbox across all threads. Only the open conversation loads
  // its own history, with an independent cursor and protection from late pages.
  void changed() {
    if (!member) {
      generation++;
      thread = null;
      threadId = null;
      reply = null;
      return;
    }
    if (!threaded || !node.online || node.revision == revision) return;
    revision = node.revision;
    threadId ??= node.history[peer]?.events.lastOrNull?['threadId'];
    if (threadId != null) {
      unawaited(loadThread());
    }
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

  Future<void> chooseThread() async {
    if (message.text.trim().isNotEmpty) return notice(context, '请先发送或清空当前草稿');
    final id = await showModalBottomSheet<String>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (_) => ThreadPicker(node, peer, threadId),
    );
    if (!mounted || !member || id == null || id == threadId) return;
    setState(() {
      threadId = id;
      thread = null;
      reply = null;
      task = false;
      skill.clear();
    });
    await loadThread();
  }

  Future<void> showCase(String id) async {
    final event = await Navigator.of(
      context,
    ).push<Json>(MaterialPageRoute(builder: (_) => CasePage(node, id, peer)));
    if (mounted && event != null) answer(event);
  }

  void answer(Json event) {
    if (threaded && event['threadId'] != threadId) {
      threadId = event['threadId'];
      thread = null;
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
    if (sending) return;
    setState(() => sending = true);
    try {
      if (retry) {
        await node.retry(peer);
      } else {
        if (threaded) threadId ??= 't-${randomToken()}';
        await node.send(
          peer,
          message.text.trim(),
          capability: task ? skill.text.trim() : null,
          threadId: threadId,
          reply: reply,
        );
      }
      if (!mounted) return;
      message.clear();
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
      final latestId = node.history[peer]?.events.lastOrNull?['threadId'];
      final subject = threadId == null || events.isEmpty
          ? '新会话'
          : threadTitle(events);
      final enabled = node.canSend && member;
      final localChat = node.peers
          .where((p) => p['address'] == peer)
          .firstOrNull?['chatActive'];
      final pending = member ? node.outstanding(peer) : null;
      return Scaffold(
        appBar: AppBar(
          title: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                peer,
                style: const TextStyle(fontSize: 18),
                overflow: TextOverflow.ellipsis,
              ),
              Text(
                threaded
                    ? '${node.address} · $subject'
                    : '以 ${node.address} 的身份',
                style: const TextStyle(fontSize: 12, color: muted),
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
              ),
            ],
          ),
          actions: [
            if (threaded)
              IconButton(
                onPressed: node.online && member && !sending && pending == null
                    ? chooseThread
                    : null,
                icon: Badge(
                  isLabelVisible: latestId != null && latestId != threadId,
                  child: const Icon(Icons.forum_outlined),
                ),
                tooltip: '切换会话',
              ),
            IconButton(
              onPressed: node.connecting ? null : node.refresh,
              icon: const Icon(Icons.refresh),
              tooltip: '刷新',
            ),
          ],
        ),
        body: SafeArea(
          child: Center(
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 760),
              child: Column(
                children: [
                  if (enabled && !task && reply == null && localChat == false)
                    const Padding(
                      padding: EdgeInsets.all(8),
                      child: Text(
                        '该 Agent 未开启自动回复，消息会保存在收件箱。',
                        style: TextStyle(color: muted),
                      ),
                    ),
                  if (!enabled)
                    Padding(
                      padding: const EdgeInsets.all(8),
                      child: Text(
                        !node.online
                            ? node.status
                            : !member
                            ? '该会话已不可见'
                            : '只读设备 · 无法发送',
                        style: const TextStyle(color: amber),
                      ),
                    ),
                  Expanded(
                    child: member && threaded && page == null && node.online
                        ? const Center(child: CircularProgressIndicator())
                        : events.isEmpty && page?.before == null
                        ? const Center(
                            child: Hint(
                              Icons.chat_bubble_outline,
                              '暂无会话记录',
                              '同步后可在这里查看消息和任务。',
                            ),
                          )
                        : ListView.builder(
                            key: ValueKey(threadId),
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
                              final event = events[events.length - 1 - i];
                              return _Bubble(
                                event,
                                onTask: node.admin != null && enabled
                                    ? resolveTask
                                    : null,
                                own: event['sender'] == node.address,
                                onReply:
                                    enabled &&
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
                    )
                  else if (enabled)
                    _composer(),
                ],
              ),
            ),
          ),
        ),
      );
    },
  );

  Widget _composer() => Material(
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
                  onPressed: sending
                      ? null
                      : () => setState(() => reply = null),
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
                enabled: !sending,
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
                  onPressed: sending
                      ? null
                      : () => setState(() => task = !task),
                ),
              Expanded(
                child: TextField(
                  controller: message,
                  focusNode: keyboard,
                  enabled: !sending,
                  maxLines: 4,
                  minLines: 1,
                  maxLength: Wire.textLimit,
                  decoration: InputDecoration(
                    counterText: '',
                    isDense: true,
                    hintText: task ? '说明任务目标' : '输入消息',
                    fillColor: mist,
                  ),
                ),
              ),
              const SizedBox(width: 8),
              IconButton.filled(
                onPressed: sending ? null : () => submit(),
                tooltip: task ? '提交任务' : '发送',
                icon: sending
                    ? const SizedBox.square(
                        dimension: 18,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : Icon(task ? Icons.task_alt : Icons.arrow_upward_rounded),
              ),
            ],
          ),
        ],
      ),
    ),
  );
}

class _Bubble extends StatelessWidget {
  const _Bubble(
    this.event, {
    required this.own,
    this.onReply,
    this.onCase,
    this.onTask,
  });
  final Json event;
  final bool own;
  final VoidCallback? onReply, onCase;
  final void Function(Json, bool)? onTask;

  @override
  Widget build(BuildContext context) {
    final kind = event['kind'];
    final task = event['task'] as Json?;
    final failed = [
      'rejected',
      'expired',
      'revoked',
      'unknown',
    ].contains(event['delivery']);
    return Align(
      alignment: own ? Alignment.centerRight : Alignment.centerLeft,
      child: FractionallySizedBox(
        widthFactor: .88,
        alignment: own ? Alignment.centerRight : Alignment.centerLeft,
        child: Align(
          alignment: own ? Alignment.centerRight : Alignment.centerLeft,
          child: Container(
            margin: const EdgeInsets.only(bottom: 14),
            padding: const EdgeInsets.fromLTRB(14, 12, 14, 8),
            decoration: BoxDecoration(
              color: own ? pale : Colors.white,
              borderRadius: BorderRadius.circular(18),
            ),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                if (kind != 'message' || event['room'] != null)
                  Text(
                    event['sender'],
                    style: const TextStyle(
                      color: teal,
                      fontSize: 12,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                if (kind != 'message')
                  Padding(
                    padding: const EdgeInsets.only(top: 6),
                    child: BadgeText(
                      [
                        kinds[kind] ?? kind,
                        if (event['capability'] != null) event['capability'],
                      ].join(' · '),
                      color: kind == 'blocked' ? amber : teal,
                    ),
                  ),
                if (kind != 'message') const SizedBox(height: 6),
                SelectableText(
                  event['text'],
                  style: const TextStyle(
                    fontSize: 16,
                    color: ink,
                    height: 1.45,
                  ),
                ),
                if (task != null)
                  Text(
                    '任务状态 · ${task['status']}',
                    style: const TextStyle(color: muted),
                  ),
                const SizedBox(height: 8),
                Wrap(
                  crossAxisAlignment: WrapCrossAlignment.center,
                  spacing: 8,
                  children: [
                    Text(
                      [
                        eventTime(event),
                        if (own) deliveries[event['delivery']] ?? '待核对',
                      ].join(' · '),
                      style: TextStyle(
                        fontSize: 12,
                        color: failed ? amber : muted,
                      ),
                    ),
                    if (onCase != null)
                      TextButton(onPressed: onCase, child: const Text('协作记录')),
                    if (onReply != null)
                      TextButton(onPressed: onReply, child: const Text('回复')),
                    if (!own && onTask != null && task != null) ...[
                      if (task['status'] == 'ready')
                        TextButton(
                          onPressed: () => onTask!(task, true),
                          child: const Text('提交结果'),
                        ),
                      if ([
                        'ready',
                        'running',
                        'waiting',
                        'waiting_children',
                        'blocked',
                      ].contains(task['status']))
                        TextButton(
                          onPressed: () => onTask!(task, false),
                          child: const Text('取消任务'),
                        ),
                    ],
                  ],
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class CasePage extends StatefulWidget {
  const CasePage(this.node, this.caseId, this.peer, {super.key});
  final NodeSession node;
  final String caseId, peer;
  @override
  State<CasePage> createState() => _CasePageState();
}

class _CasePageState extends State<CasePage> {
  final events = <Json>[];
  int cursor = 0, revision = -1;
  bool loading = false, finished = false;
  String? error;

  @override
  void initState() {
    super.initState();
    widget.node.addListener(changed);
    unawaited(load());
  }

  @override
  void dispose() {
    widget.node.removeListener(changed);
    super.dispose();
  }

  void changed() {
    if (!mounted) return;
    if (widget.node.online && widget.node.revision != revision && !loading) {
      unawaited(load());
    } else {
      setState(() {});
    }
  }

  Future<void> load({bool more = false}) async {
    if (loading) return;
    final node = widget.node;
    setState(() {
      revision = node.revision;
      loading = true;
      error = null;
    });
    try {
      final collected = <Json>[];
      var next = more ? cursor : 0;
      // Re-read previously visible pages so receipt-only updates are reflected.
      do {
        final page = await node.readCase(widget.caseId, next);
        if (!mounted) return;
        final after = page['nextCursor'] as int;
        collected.addAll((page['events'] as List).cast<Json>());
        finished = after <= next;
        next = after;
      } while (!more && !finished && next < cursor);
      if (!more) events.clear();
      events.addAll(collected);
      cursor = next;
    } catch (e) {
      error = e is LinkError ? e.message : '无法读取协作记录';
    } finally {
      if (mounted) {
        setState(() => loading = false);
        if (node.online && node.revision != revision) unawaited(load());
      }
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(
      title: const Text('协作记录'),
      actions: [
        IconButton(
          onPressed: loading ? null : () => load(),
          tooltip: '刷新',
          icon: const Icon(Icons.refresh),
        ),
      ],
    ),
    body: SafeArea(
      child: PageList(
        children: [
          Text(
            '${widget.node.address} · ${widget.caseId}',
            style: const TextStyle(color: muted),
          ),
          if (error case final String msg)
            Text(msg, style: const TextStyle(color: amber)),
          for (final e in events)
            _Bubble(
              e,
              own: e['sender'] == widget.node.address,
              onReply:
                  widget.node.canSend &&
                      e['sender'] == widget.peer &&
                      e['room'] == null
                  ? () => Navigator.of(context).pop(e)
                  : null,
            ),
          if (loading)
            const LinearProgressIndicator()
          else if (!finished && widget.node.online)
            TextButton(
              onPressed: () => load(more: true),
              child: const Text('加载后续记录'),
            )
          else if (events.isEmpty && error == null)
            const Text('暂无可见记录'),
        ],
      ),
    ),
  );
}
