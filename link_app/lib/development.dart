import 'dart:async';

import 'package:flutter/material.dart';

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
  String get agent => agentName(widget.share["provider"]);
  String state = 'loading';
  String? receipt;
  String? uncertain;
  List<Json> entries = [];
  Json? prompt;
  Timer? timer;
  bool reading = false, sending = false, foreground = true;
  int revision = 0;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    node.addListener(changed);
    final cached = node.cachedDevelopment(share);
    if (cached != null) {
      state = cached['state'] ?? 'idle';
      entries = (cached['messages'] as List? ?? const []).cast<Json>();
    }
    refresh();
  }

  @override
  void dispose() {
    node.removeListener(changed);
    WidgetsBinding.instance.removeObserver(this);
    timer?.cancel();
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
    if (node.pendingPrompt(share) != prompt?['id']) prompt = null;
    if (!visible || !node.online) {
      timer?.cancel();
      timer = null;
      prompt = null;
      revision++;
      if (!visible) {
        entries = [];
        draft.clear();
        receipt = null;
      }
      state = 'offline';
    } else if ((state == 'offline' && timer == null) ||
        (prompt == null && node.pendingPrompt(share) != null)) {
      refresh();
    }
    setState(() {});
  }

  Future<void> refresh() async {
    if (reading || sending || !visible || !node.online || !foreground) return;
    timer?.cancel();
    reading = true;
    final ticket = revision;
    try {
      final reply = await node.project(share);
      if (!mounted || !visible || ticket != revision) return;
      final next = (reply['messages'] as List).cast<Json>();
      setState(() {
        state = reply['state'];
        prompt = reply['prompt'];
        if (prompt?['id'] != node.pendingPrompt(share)) prompt = null;
        if (state != 'offline') {
          if (next.isNotEmpty &&
              next.last['role'] == 'assistant' &&
              (entries.isEmpty || entries.last["text"] != next.last['text'])) {
            receipt = null;
          }
          entries = next;
        }
      });
      unawaited(node.cacheDevelopment(share, reply));
    } catch (_) {
      if (mounted && ticket == revision) setState(() => state = 'offline');
    } finally {
      reading = false;
      if (mounted && foreground && visible && node.online && !sending) {
        timer = Timer(
          Duration(seconds: state == 'running' || receipt != null ? 3 : 12),
          refresh,
        );
      }
    }
  }

  Future<void> submit() async {
    if (sending || !visible || !node.canSend) return;
    final text = draft.text.trim();
    if (text.isEmpty) return;
    final key = uncertain ?? 'dev-${randomToken()}';
    setState(() {
      sending = true;
      revision++;
    });
    timer?.cancel();
    try {
      final result = await node.project(share, text: text, request: key);
      if (!mounted || !visible) return;
      switch (result['state']) {
        case 'accepted':
        case 'queued':
          draft.clear();
          uncertain = null;
          receipt = result['state'] == 'queued'
              ? '已排队，当前工作完成后继续'
              : '指令已提交，等待进度';
        case 'offline':
          notice(context, '电脑上的 $agent 暂时无法连接，指令未提交');
        default:
          uncertain = key;
      }
    } catch (e) {
      if (mounted && visible) uncertain = key;
    } finally {
      if (mounted) {
        setState(() => sending = false);
        await refresh();
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final available = node.canSend && visible;
    final status = !visible
        ? '已停止分享'
        : !node.online
        ? '电脑离线'
        : switch (state) {
            'idle' => '可以继续',
            'waiting' => prompt == null ? '请查看电脑' : '等你确认',
            'running' => '正在开发',
            'failed' => '上一轮未完成',
            'offline' => '暂时连不上 $agent',
            _ => '正在连接',
          };
    return PopScope(
      canPop: !sending,
      child: Scaffold(
        appBar: AppBar(
          title: Text(widget.share['title'], overflow: TextOverflow.ellipsis),
          actions: [
            IconButton(
              onPressed: available ? refresh : null,
              icon: const Icon(Icons.refresh_rounded),
              tooltip: '刷新进度',
            ),
          ],
        ),
        body: SafeArea(
          child: Center(
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 760),
              child: Column(
                children: [
                  Material(
                    color: Colors.white,
                    child: Padding(
                      padding: const EdgeInsets.fromLTRB(18, 10, 18, 14),
                      child: Row(
                        children: [
                          Expanded(
                            child: Text(
                              '$agent · ${node.label}',
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: const TextStyle(
                                fontWeight: FontWeight.w600,
                              ),
                            ),
                          ),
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
                  ),
                  Expanded(
                    child: entries.isEmpty
                        ? Center(
                            child: SingleChildScrollView(
                              child: Hint(
                                Icons.terminal_rounded,
                                '继续开发',
                                '描述下一步要做的事，$agent 会在这台电脑的原会话中继续。这里显示分享后的进度。',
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
                              final own = e['role'] == 'user';
                              final intermediate =
                                  !own && e['role'] != 'assistant';
                              final label = e['role'] == 'tool'
                                  ? '执行过程'
                                  : e['role'] == 'progress'
                                  ? '进度'
                                  : null;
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
                                        color: intermediate
                                            ? mist
                                            : own
                                            ? pale
                                            : Colors.white,
                                        borderRadius: BorderRadius.circular(16),
                                      ),
                                      child: Column(
                                        crossAxisAlignment:
                                            CrossAxisAlignment.start,
                                        children: [
                                          if (label != null)
                                            Padding(
                                              padding: const EdgeInsets.only(
                                                bottom: 5,
                                              ),
                                              child: Text(
                                                label,
                                                style: const TextStyle(
                                                  color: muted,
                                                  fontSize: 12,
                                                  fontWeight: FontWeight.w600,
                                                ),
                                              ),
                                            ),
                                          MarkupText(
                                            e['text'],
                                            dense: intermediate,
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
                      tileColor: Colors.white,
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
                                uncertain = null;
                                draft.clear();
                              }),
                        child: const Text('清除'),
                      ),
                    ),
                  if (visible)
                    Material(
                      color: Colors.white,
                      child: Padding(
                        padding: const EdgeInsets.fromLTRB(14, 10, 14, 12),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            const Text(
                              '开发指令可修改项目文件、运行命令',
                              style: TextStyle(fontSize: 12, color: muted),
                            ),
                            const SizedBox(height: 6),
                            Row(
                              crossAxisAlignment: CrossAxisAlignment.end,
                              children: [
                                Expanded(
                                  child: TextField(
                                    controller: draft,
                                    readOnly: sending || uncertain != null,
                                    minLines: 1,
                                    maxLines: 4,
                                    maxLength: Wire.textLimit,
                                    decoration: const InputDecoration(
                                      hintText: '下一步要做什么？',
                                      counterText: '',
                                      fillColor: mist,
                                      filled: true,
                                      border: OutlineInputBorder(
                                        borderSide: BorderSide.none,
                                        borderRadius: BorderRadius.all(
                                          Radius.circular(18),
                                        ),
                                      ),
                                    ),
                                  ),
                                ),
                                const SizedBox(width: 8),
                                FilledButton(
                                  onPressed:
                                      !available ||
                                          sending ||
                                          state == 'loading' ||
                                          state == 'offline'
                                      ? null
                                      : submit,
                                  child: Text(
                                    uncertain != null
                                        ? '重试'
                                        : sending
                                        ? '提交中'
                                        : state == 'running'
                                        ? '排队'
                                        : '发送',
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
