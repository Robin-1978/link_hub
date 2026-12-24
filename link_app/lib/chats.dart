import 'package:flutter/material.dart';

import 'admin.dart';
import 'conversation.dart';
import 'identity.dart';
import 'session.dart';
import 'threads.dart';
import 'ui.dart';

/// A thread is scoped by the selected local identity and the peer, even when
/// two contacts supply the same Link ID. The Node owns the complete archive.
class ChatPreview {
  ChatPreview(this.peer, this.id);
  final String peer;
  final String? id;
  final events = <Json>[];
  Json? get last => events.lastOrNull;
  String get title => events.isEmpty || id == null ? peer : threadTitle(events);
  int get order => last?['_seq'] ?? last?['createdAt'] ?? -1;
}

List<ChatPreview> recentThreads(NodeSession s) {
  final groups = <(String, String?), ChatPreview>{};
  for (final peer in s.conversations) {
    final events = s.history[peer]?.events ?? const <Json>[];
    if (events.isEmpty) groups[(peer, null)] = ChatPreview(peer, null);
    for (final e in events) {
      final id = s.supportsThreads && !peer.startsWith('#')
          ? e['threadId'] as String
          : null;
      final group = groups.putIfAbsent((peer, id), () => ChatPreview(peer, id));
      group.events.add(e);
    }
  }
  return groups.values.toList()..sort((a, b) => b.order.compareTo(a.order));
}

String _path(NodeSession s, String peer) {
  if (!s.online) return '离线';
  if (peer.startsWith('#')) return '房间';
  final item = s.peers.where((e) => e['address'] == peer).firstOrNull;
  return switch (item?['chatActive']) {
    true => '自动回复',
    false => '自动回复已关',
    _ => paths[item?['path']] ?? '',
  };
}

class ChatHeader extends StatelessWidget {
  const ChatHeader(this.session, {super.key});
  final NodeSession session;

  Future<void> choose(BuildContext context) async {
    final s = session;
    final identity = s.address;
    final contacts = s.conversations.where((p) => !p.startsWith('#')).toList();
    final peer = await showModalBottomSheet<String>(
      context: context,
      showDragHandle: true,
      isScrollControlled: true,
      builder: (context) => SafeArea(
        child: ConstrainedBox(
          constraints: BoxConstraints(
            maxHeight: MediaQuery.sizeOf(context).height * .65,
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Text('新建会话', style: Theme.of(context).textTheme.titleLarge),
              Padding(
                padding: const EdgeInsets.only(top: 6, bottom: 12),
                child: Text(
                  '选择联系人 · 以 $identity 发送',
                  style: const TextStyle(color: muted),
                ),
              ),
              Flexible(
                child: ListView(
                  shrinkWrap: true,
                  children: [
                    for (final p in contacts)
                      ListTile(
                        leading: const CircleAvatar(
                          backgroundColor: pale,
                          child: Icon(Icons.chat_bubble_outline, color: teal),
                        ),
                        title: Text(p),
                        subtitle: Text(_path(s, p)),
                        trailing: const Icon(Icons.chevron_right),
                        onTap: () => Navigator.pop(context, p),
                      ),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
    if (!context.mounted ||
        peer == null ||
        s.address != identity ||
        !s.canSend ||
        !s.conversations.contains(peer)) {
      return;
    }
    if (s.outstanding(peer) != null) return notice(context, '请先核对与该联系人的上次发送结果');
    openConversation(context, s, peer, initialThread: 't-${randomToken()}');
  }

  @override
  Widget build(BuildContext context) {
    final s = session;
    final create =
        s.supportsThreads && s.conversations.any((p) => !p.startsWith('#'));
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    s.label,
                    style: const TextStyle(
                      fontWeight: FontWeight.w700,
                      fontSize: 19,
                    ),
                    overflow: TextOverflow.ellipsis,
                  ),
                  Text(
                    s.online
                        ? '${s.connectionPath} · ${stamp(s.synced)}'
                        : s.status,
                    style: const TextStyle(color: muted, fontSize: 12),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                ],
              ),
            ),
            if (create)
              FilledButton.icon(
                onPressed: s.canSend ? () => choose(context) : null,
                icon: const Icon(Icons.add, size: 19),
                label: const Text('新会话'),
              ),
            if (s.admin != null)
              IconButton(
                tooltip: '管理联系人',
                icon: const Icon(Icons.person_add_alt_1_outlined),
                onPressed: s.online ? () => openAdmin(context, s) : null,
              ),
          ],
        ),
        const SizedBox(height: 10),
        if (s.admin != null)
          IdentitySwitch(s)
        else
          Text(s.address, style: const TextStyle(color: muted)),
        if (s.conversations.isEmpty)
          const Padding(
            padding: EdgeInsets.only(top: 16),
            child: Text('暂无会话，请在节点中添加联系人。', style: TextStyle(color: muted)),
          ),
      ],
    );
  }
}

List<Widget> recentChats(NodeSession s) => [
  for (final t in recentThreads(s)) _ThreadTile(s, t),
];

class _ThreadTile extends StatelessWidget {
  const _ThreadTile(this.s, this.thread);
  final NodeSession s;
  final ChatPreview thread;
  @override
  Widget build(BuildContext context) {
    final peer = thread.peer;
    final last = thread.last;
    final room = peer.startsWith('#');
    final unread = thread.events.any(
      (e) =>
          e['sender'] != s.address &&
          e['kind'] != 'started' &&
          !s.seen(peer, e),
    );
    final preview = last == null ? '开始对话' : last['text'] as String;
    return Card(
      child: ListTile(
        contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 6),
        leading: Badge(
          isLabelVisible: unread,
          backgroundColor: teal,
          child: CircleAvatar(
            backgroundColor: pale,
            foregroundColor: teal,
            child: room
                ? const Icon(Icons.tag)
                : Text(peer.split('/').last[0].toUpperCase()),
          ),
        ),
        title: Text(
          thread.title,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          style: TextStyle(
            fontSize: 16,
            fontWeight: unread ? FontWeight.bold : FontWeight.w600,
          ),
        ),
        subtitle: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (thread.id != null)
              Text(
                peer,
                style: const TextStyle(color: teal, fontSize: 12),
                overflow: TextOverflow.ellipsis,
              ),
            if (thread.id == null || thread.events.length > 1)
              Text(
                preview,
                style: const TextStyle(color: muted, fontSize: 13),
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
              ),
          ],
        ),
        trailing: Column(
          mainAxisAlignment: MainAxisAlignment.center,
          crossAxisAlignment: CrossAxisAlignment.end,
          children: [
            if (last != null)
              Text(
                eventTime(last),
                style: const TextStyle(fontSize: 12, color: muted),
              ),
            Text(
              _path(s, peer),
              style: const TextStyle(fontSize: 12, color: teal),
            ),
          ],
        ),
        onTap: () =>
            openConversation(context, s, peer, initialThread: thread.id),
      ),
    );
  }
}
