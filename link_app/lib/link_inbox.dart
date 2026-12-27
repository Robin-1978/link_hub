import 'package:flutter/material.dart';

import 'conversation.dart';
import 'identity.dart';
import 'inbox.dart';
import 'localization.dart';
import 'session.dart';
import 'ui.dart';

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

class LinkInboxPage extends StatelessWidget {
  const LinkInboxPage(this.sessions, {super.key});
  final List<NodeSession> sessions;

  String _key(Activity item) =>
      '${item.$1.address}|${item.$2}|${item.$3["eventId"]}';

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
        ),
        body: SafeArea(
          child: PageList(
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
                        style: const TextStyle(fontWeight: FontWeight.w700),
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
                  ActivityCard(item.$1, item.$2, item.$3),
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
              if (inbox.newCount == 0 && recent.isEmpty && attention.isEmpty)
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
  const ActivityCard(this.session, this.peer, this.event, {super.key});
  final NodeSession session;
  final String peer;
  final Json event;

  @override
  Widget build(BuildContext context) {
    final bad = [
      'rejected',
      'expired',
      'unknown',
      'revoked',
    ].contains(event['delivery']);
    final label = bad
        ? deliveryLabel(context, event['delivery'])
        : kindLabel(context, event['kind']);
    final attachments =
        (event['attachments'] as List?)?.cast<Json>() ?? const [];
    return Card(
      child: ListTile(
        contentPadding: const EdgeInsets.symmetric(vertical: 6, horizontal: 16),
        title: Row(
          children: [
            BadgeText(
              label,
              color: bad || event['kind'] == 'blocked' ? amber : teal,
            ),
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
        trailing: const Icon(Icons.chevron_right),
        onTap: () => openConversation(context, session, peer, focus: event),
      ),
    );
  }
}
