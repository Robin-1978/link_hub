import 'package:flutter/material.dart';

import 'conversation.dart';
import 'identity.dart';
import 'inbox.dart';
import 'localization.dart';
import 'session.dart';
import 'ui.dart';
import 'work.dart';

class LinkInboxCard extends StatelessWidget {
  const LinkInboxCard(this.sessions, this.inbox, {super.key});
  final List<NodeSession> sessions;
  final Inbox inbox;

  @override
  Widget build(BuildContext context) {
    final unread = inbox.newCount;
    final subtitle = unread > 0
        ? tr(
            context,
            '$unread 条未读 · ${inbox.recent.length} 个会话',
            '$unread unread · ${inbox.recent.length} conversations',
          )
        : inbox.recent.isEmpty
        ? tr(context, '暂无动态 · 查看收件箱', 'No activity · Open inbox')
        : tr(
            context,
            '${inbox.recent.length} 个会话 · 查看最近动态',
            '${inbox.recent.length} conversations · View recent activity',
          );
    return Card(
      child: ListTile(
        leading: const Icon(Icons.inbox_outlined, color: teal),
        title: const LocalizedText('Link 收件箱', english: 'Link Inbox'),
        subtitle: Text(subtitle),
        trailing: Badge.count(
          count: unread > 99 ? 99 : unread,
          isLabelVisible: unread > 0,
          child: const Icon(Icons.chevron_right_rounded),
        ),
        onTap: () => Navigator.of(
          context,
        ).push(MaterialPageRoute(builder: (_) => LinkInboxPage(sessions))),
      ),
    );
  }
}

class LinkInboxPage extends StatefulWidget {
  const LinkInboxPage(this.sessions, {super.key});
  final List<NodeSession> sessions;

  @override
  State<LinkInboxPage> createState() => _LinkInboxPageState();
}

class _LinkInboxPageState extends State<LinkInboxPage> {
  List<NodeSession> get sessions => widget.sessions;
  int mode = 0;
  bool loading = false;

  Widget history(BuildContext context) {
    final rows = <Activity>[];
    final older = <(NodeSession, String)>[];
    for (final node in sessions) {
      for (final entry in node.history.entries) {
        for (final event in entry.value.events) {
          if (mode == 2 &&
              (event['attachments'] as List? ?? const []).isEmpty) {
            continue;
          }
          rows.add((node, entry.key, event));
        }
        if (node.online && entry.value.before != null) {
          older.add((node, entry.key));
        }
      }
    }
    rows.sort(
      (a, b) => (b.$3['createdAt'] as int).compareTo(a.$3['createdAt'] as int),
    );
    return ListView.builder(
      padding: const EdgeInsets.all(14),
      itemCount: rows.length + 1,
      itemBuilder: (context, i) {
        if (i < rows.length) {
          final (node, peer, event) = rows[i];
          return Padding(
            padding: const EdgeInsets.only(bottom: 8),
            child: ActivityCard(node, peer, event),
          );
        }
        if (older.isEmpty) {
          return rows.isNotEmpty
              ? const SizedBox.shrink()
              : Center(child: Text(tr(context, '暂无记录', 'No records yet')));
        }
        return TextButton(
          onPressed: loading
              ? null
              : () async {
                  setState(() => loading = true);
                  try {
                    for (final (node, peer) in older) {
                      if (!mounted) return;
                      await node.older(peer);
                    }
                  } catch (e) {
                    if (context.mounted) notice(context, e);
                  } finally {
                    if (mounted) setState(() => loading = false);
                  }
                },
          child: Text(
            loading
                ? tr(context, '正在加载…', 'Loading…')
                : tr(context, '加载更早记录', 'Load earlier records'),
          ),
        );
      },
    );
  }

  String _key(Activity item) =>
      '${item.$1.nodeKey}|${item.$1.address}|${item.$2}|${item.$3["eventId"]}';

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: Listenable.merge(sessions),
    builder: (context, _) {
      final inbox = Inbox(sessions);
      final shown = <String>{};
      final attention = inbox.attention;
      shown.addAll(attention.map(_key));
      final unread = inbox.unread
          .where((item) => shown.add(_key(item)))
          .toList();
      final recent = inbox.recent
          .where((item) => !shown.contains(_key(item)))
          .take(12)
          .toList();
      return Scaffold(
        appBar: AppBar(
          title: const LocalizedText('Link 收件箱', english: 'Link Inbox'),
          bottom: PreferredSize(
            preferredSize: const Size.fromHeight(48),
            child: Padding(
              padding: const EdgeInsets.only(bottom: 6),
              child: SegmentedButton<int>(
                showSelectedIcon: false,
                segments: [
                  ButtonSegment(
                    value: 0,
                    label: Text(tr(context, '动态', 'Activity')),
                  ),
                  ButtonSegment(
                    value: 1,
                    label: Text(tr(context, '全部记录', 'History')),
                  ),
                  ButtonSegment(
                    value: 2,
                    label: Text(tr(context, '附件', 'Files')),
                  ),
                ],
                selected: {mode},
                onSelectionChanged: (s) => setState(() => mode = s.single),
              ),
            ),
          ),
        ),
        body: SafeArea(
          child: mode != 0
              ? history(context)
              : PageList(
                  children: [
                    if (inbox.newCount > 0)
                      Row(
                        children: [
                          Expanded(
                            child: Text(
                              tr(
                                context,
                                '${inbox.newCount} 条未读',
                                '${inbox.newCount} unread',
                              ),
                              style: const TextStyle(
                                fontWeight: FontWeight.w700,
                              ),
                            ),
                          ),
                          TextButton.icon(
                            onPressed: inbox.markAll,
                            icon: const Icon(Icons.done_all, size: 18),
                            label: const LocalizedText(
                              '全部已读',
                              english: 'Mark all read',
                            ),
                          ),
                        ],
                      ),
                    if (attention.isNotEmpty) ...[
                      Section(tr(context, '需要核对', 'Needs review')),
                      for (final item in attention)
                        ActivityCard(
                          item.$1,
                          item.$2,
                          item.$3,
                          dismissible: true,
                        ),
                    ],
                    if (unread.isNotEmpty) ...[
                      Section(tr(context, '未读动态', 'Unread activity')),
                      for (final item in unread)
                        ActivityCard(item.$1, item.$2, item.$3),
                    ],
                    if (recent.isNotEmpty) ...[
                      Section(tr(context, '最近动态', 'Recent activity')),
                      for (final item in recent)
                        ActivityCard(item.$1, item.$2, item.$3),
                    ],
                    if (inbox.newCount == 0 &&
                        recent.isEmpty &&
                        attention.isEmpty)
                      Hint(
                        Icons.inbox_outlined,
                        tr(context, '收件箱为空', 'Inbox is empty'),
                        tr(
                          context,
                          '新的 Link 消息会在这里出现。',
                          'New Link messages will appear here.',
                        ),
                      ),
                  ],
                ),
        ),
      );
    },
  );
}

class ActivityCard extends StatelessWidget {
  const ActivityCard(
    this.session,
    this.peer,
    this.event, {
    this.dismissible = false,
    super.key,
  });
  final bool dismissible;
  final NodeSession session;
  final String peer;
  final Json event;

  @override
  Widget build(BuildContext context) {
    final bad = workFailed(event);
    final waiting = workWaiting(event);
    final label = bad || waiting
        ? workStateLabel(context, workStateOf(event))
        : workTypeLabel(context, workTypeOf(event));
    final attachments =
        (event['attachments'] as List?)?.cast<Json>() ?? const [];
    return Card(
      child: ListTile(
        contentPadding: const EdgeInsets.symmetric(vertical: 6, horizontal: 16),
        title: Row(
          children: [
            BadgeText(label, color: bad || waiting ? amber : teal),
            const SizedBox(width: 8),
            Expanded(
              child: Text(
                peerLabel(peer),
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
              ),
            ),
          ],
        ),
        subtitle: Padding(
          padding: const EdgeInsets.only(top: 6),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(event['text'], maxLines: 2, overflow: TextOverflow.ellipsis),
              if (attachments.isNotEmpty)
                Text(
                  attachments.map((a) => a['name']).join(' · '),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
              if (attachments.isNotEmpty)
                Padding(
                  padding: const EdgeInsets.only(top: 5),
                  child: Row(
                    children: [
                      Icon(
                        Icons.attach_file_rounded,
                        size: 15,
                        color: Theme.of(context).colorScheme.primary,
                      ),
                      const SizedBox(width: 4),
                      Text(
                        tr(
                          context,
                          '${attachments.length} 个附件 · 打开会话查看',
                          '${attachments.length} attachment(s) · Open conversation',
                        ),
                        style: TextStyle(
                          color: Theme.of(context).colorScheme.primary,
                          fontSize: 12,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                    ],
                  ),
                ),
              const SizedBox(height: 4),
              Text(
                '${session.personal ? session.label : peerLabel(session.address)} · ${eventTime(event)}',
                style: TextStyle(
                  color: Theme.of(context).colorScheme.onSurfaceVariant,
                  fontSize: 12,
                ),
              ),
            ],
          ),
        ),
        trailing: dismissible && session.cache != null
            ? PopupMenuButton<String>(
                tooltip: tr(context, '处理提醒', 'Review reminder'),
                onSelected: (_) =>
                    session.markRead(peer, [event], dismiss: true),
                itemBuilder: (_) => [
                  PopupMenuItem(
                    value: 'dismiss',
                    child: Text(tr(context, '忽略此提醒', 'Dismiss reminder')),
                  ),
                ],
              )
            : const Icon(Icons.chevron_right),
        onTap: () => openConversation(context, session, peer, focus: event),
      ),
    );
  }
}
