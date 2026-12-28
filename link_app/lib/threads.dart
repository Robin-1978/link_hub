import 'dart:async';

import 'package:flutter/material.dart';

import 'identity.dart';
import 'localization.dart';
import 'session.dart';
import 'ui.dart';
import 'work.dart';

String newThreadId() => 't-${randomToken()}';

String compactLine(String text) => text.replaceAll(RegExp(r'\s+'), ' ').trim();

String threadTitle(List<Json> events) {
  final opening = events.where((e) => workTypeOf(e) != 'progress').firstOrNull;
  return opening == null ? '新会话' : compactLine(opening['text']);
}

/// One identity and one peer per view. Counts here describe cached messages;
/// the Node supplies full titles and counts for a partially loaded history.
class Topic {
  Topic(this.id);
  final String id;
  final events = <Json>[];
  int unread = 0;
  Json? get last => events.lastOrNull;
  String get title => threadTitle(events);
}

Map<String, Topic> cachedTopics(NodeSession node, String peer) {
  final topics = <String, Topic>{};
  for (final event in node.history[peer]?.events ?? const <Json>[]) {
    final id = workOf(event)['threadId'] as String;
    final topic = topics.putIfAbsent(id, () => Topic(id));
    topic.events.add(event);
    if (event['sender'] != node.address &&
        workTypeOf(event) != 'progress' &&
        !node.seen(peer, event)) {
      topic.unread++;
    }
  }
  return topics;
}

Future<String?> pickThread(
  BuildContext context,
  NodeSession node,
  String peer,
  String? selected,
) => showModalBottomSheet<String>(
  context: context,
  showDragHandle: true,
  isScrollControlled: true,
  useSafeArea: true,
  builder: (_) => ThreadPicker(node, peer, selected),
);

class TopicBar extends StatelessWidget implements PreferredSizeWidget {
  const TopicBar({super.key, required this.title, this.choose, this.create});
  final String title;
  final VoidCallback? choose, create;

  @override
  Size get preferredSize => const Size.fromHeight(48);

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(horizontal: 10),
    child: Row(
      children: [
        Expanded(
          child: Semantics(
            label: tr(context, '切换会话', 'Switch session'),
            button: true,
            child: Tooltip(
              message: tr(context, '切换会话', 'Switch session'),
              excludeFromSemantics: true,
              child: InkWell(
                onTap: choose,
                borderRadius: BorderRadius.circular(10),
                child: Padding(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 8,
                    vertical: 12,
                  ),
                  child: Row(
                    children: [
                      const Icon(Icons.forum_outlined, color: teal, size: 19),
                      const SizedBox(width: 8),
                      Flexible(
                        child: Text(
                          title,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: const TextStyle(
                            fontWeight: FontWeight.w600,
                            fontSize: 14,
                          ),
                        ),
                      ),
                      const Icon(
                        Icons.expand_more_rounded,
                        color: teal,
                        size: 19,
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
        ),
        if (create != null)
          TextButton.icon(
            onPressed: create,
            icon: const Icon(Icons.add_rounded, size: 18),
            label: const LocalizedText('新会话', english: 'New session'),
          ),
      ],
    ),
  );
}

class ThreadPicker extends StatefulWidget {
  const ThreadPicker(this.node, this.peer, this.selected, {super.key});
  final NodeSession node;
  final String peer;
  final String? selected;
  @override
  State<ThreadPicker> createState() => _ThreadPickerState();
}

class _ThreadPickerState extends State<ThreadPicker> {
  final summaries = <String, Json>{};
  late final String sender = widget.node.address;
  int? before;
  bool loading = false;
  String? error;

  @override
  void initState() {
    super.initState();
    final history = widget.node.history[widget.peer];
    if (widget.node.online && (history == null || history.before != null)) {
      unawaited(load());
    }
  }

  Future<void> load() async {
    if (loading) return;
    setState(() {
      loading = true;
      error = null;
    });
    try {
      final page = await widget.node.listThreads(widget.peer, before: before);
      if (!mounted) return;
      for (final t in (page['threads'] as List).cast<Json>()) {
        summaries[t['threadId']] = t;
      }
      before = page['nextBefore'];
    } catch (e) {
      error = localizedError(context, e);
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: widget.node,
    builder: (context, _) {
      final s = widget.node;
      final scheme = Theme.of(context).colorScheme;
      final peer = widget.peer;
      if (s.address != sender || !s.conversations.contains(peer)) {
        return SafeArea(
          child: ListTile(
            title: const LocalizedText(
              '当前身份已无法访问此会话',
              english: 'This identity can no longer access the session',
            ),
          ),
        );
      }
      final topics = cachedTopics(s, peer);
      final recent = topics.values.toList()
        ..sort(
          (a, b) => (b.last?['_seq'] ?? b.last?['createdAt'] ?? 0).compareTo(
            a.last?['_seq'] ?? a.last?['createdAt'] ?? 0,
          ),
        );
      final ids = <String>{
        ...s.draftThreads(peer).toList().reversed,
        ...summaries.keys,
        for (final t in recent) t.id,
      };
      return SafeArea(
        child: SizedBox(
          height: MediaQuery.sizeOf(context).height * .68,
          child: Column(
            children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(20, 2, 14, 12),
                child: Row(
                  children: [
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            tr(context, '历史会话', 'Session history'),
                            style: Theme.of(context).textTheme.titleLarge,
                          ),
                          Text(
                            peer,
                            style: TextStyle(
                              fontSize: 13,
                              color: scheme.onSurfaceVariant,
                            ),
                            overflow: TextOverflow.ellipsis,
                          ),
                        ],
                      ),
                    ),
                    if (s.canSend)
                      TextButton.icon(
                        onPressed: () => Navigator.pop(context, newThreadId()),
                        icon: const Icon(Icons.add_rounded),
                        label: const LocalizedText(
                          '新建会话',
                          english: 'New session',
                        ),
                      ),
                  ],
                ),
              ),
              if (!s.online)
                Text(
                  tr(
                    context,
                    '离线 · 仅显示本机缓存',
                    'Offline · Showing local cache only',
                  ),
                  style: TextStyle(color: scheme.onSurfaceVariant),
                ),
              const Divider(height: 1),
              Expanded(
                child: ListView(
                  children: [
                    if (ids.isEmpty && !loading && error == null)
                      const ListTile(
                        title: LocalizedText(
                          '暂无会话记录',
                          english: 'No session history',
                        ),
                      ),
                    for (final id in ids) _topic(s, topics[id], id),
                    if (loading)
                      const LinearProgressIndicator()
                    else if (s.online && (error != null || before != null))
                      TextButton(
                        onPressed: load,
                        child: Text(
                          error ?? tr(context, '更早的会话', 'Earlier sessions'),
                        ),
                      ),
                  ],
                ),
              ),
            ],
          ),
        ),
      );
    },
  );

  Widget _topic(NodeSession s, Topic? local, String id) {
    final scheme = Theme.of(context).colorScheme;
    final info = summaries[id];
    final draft = s.draft(widget.peer, id);
    final selected = id == widget.selected;
    final unread = local?.unread ?? 0;
    final title =
        info?['title'] as String? ??
        local?.title ??
        tr(context, '新会话', 'New session');
    final count = info?['count'] ?? local?.events.length ?? 0;
    final time = info?['updatedAt'] ?? local?.last?['createdAt'];
    final partial = info == null && s.history[widget.peer]?.before != null;
    final label = [
      if (draft != null) tr(context, '草稿', 'Draft'),
      if (time != null) stamp(DateTime.fromMillisecondsSinceEpoch(time * 1000)),
      if (count > 0)
        tr(
          context,
          '$count${partial ? '+' : ''} 条消息',
          '$count${partial ? '+' : ''} messages',
        ),
      if (unread > 0) tr(context, '$unread 条未读', '$unread unread'),
    ];
    return ListTile(
      selected: selected,
      selectedTileColor: scheme.secondaryContainer,
      leading: Icon(
        selected
            ? Icons.chat_bubble_rounded
            : Icons.chat_bubble_outline_rounded,
        color: selected || unread > 0
            ? scheme.primary
            : scheme.onSurfaceVariant,
        size: 21,
      ),
      title: Text(
        compactLine(title),
        maxLines: 1,
        overflow: TextOverflow.ellipsis,
        style: TextStyle(
          fontWeight: unread > 0 || selected
              ? FontWeight.w700
              : FontWeight.w500,
        ),
      ),
      subtitle: Text(
        label.join(' · '),
        maxLines: 2,
        overflow: TextOverflow.ellipsis,
      ),
      trailing: selected ? const Icon(Icons.check_rounded) : null,
      onTap: () => Navigator.pop(context, id),
    );
  }
}
