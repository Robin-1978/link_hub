import 'package:flutter/material.dart';

import 'admin.dart';
import 'conversation.dart';
import 'identity.dart';
import 'localization.dart';
import 'session.dart';
import 'threads.dart';
import 'ui.dart';
import 'work.dart';

String _path(BuildContext context, NodeSession s, String peer) {
  if (!s.online) return tr(context, '离线', 'Offline');
  if (peer.startsWith('#')) return tr(context, '房间', 'Room');
  final item = s.peers.where((e) => e['address'] == peer).firstOrNull;
  return switch (item?['chatActive']) {
    true => tr(context, '自动回复', 'Auto-reply'),
    false => tr(context, '对方未开启自动回复', 'Auto-reply is off'),
    _ => pathLabel(context, item?['path']),
  };
}

class ChatHeader extends StatelessWidget {
  const ChatHeader(this.session, {super.key});
  final NodeSession session;

  Future<void> choose(BuildContext context) async {
    final s = session;
    final identity = s.address;
    final contacts = s.conversations.where((p) => !p.startsWith('#'));
    final peer = await showModalBottomSheet<String>(
      context: context,
      showDragHandle: true,
      isScrollControlled: true,
      useSafeArea: true,
      builder: (context) => SafeArea(
        child: ConstrainedBox(
          constraints: BoxConstraints(
            maxHeight: MediaQuery.sizeOf(context).height * .7,
          ),
          child: ListView(
            shrinkWrap: true,
            children: [
              ListTile(
                title: Text(
                  tr(context, '新建会话', 'New conversation'),
                  style: Theme.of(context).textTheme.titleLarge,
                ),
                subtitle: Text(
                  s.personal
                      ? tr(
                          context,
                          '选择想聊天的 Agent 或好友',
                          'Choose an Agent or contact to message',
                        )
                      : tr(context, '以 $identity 发送', 'Send as $identity'),
                ),
              ),
              for (final p in contacts)
                ListTile(
                  leading: _Avatar(p),
                  title: Text(peerLabel(p)),
                  subtitle: Text(_path(context, s, p)),
                  trailing: const Icon(Icons.chevron_right_rounded),
                  onTap: () => Navigator.pop(context, p),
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
    if (s.outstanding(peer) != null) {
      return notice(
        context,
        tr(
          context,
          '请先核对与该联系人的上次发送结果',
          'Review the previous send result for this contact first',
        ),
      );
    }
    openConversation(context, s, peer, initialThread: newThreadId());
  }

  @override
  Widget build(BuildContext context) {
    final s = session;
    final scheme = Theme.of(context).colorScheme;
    final canSwitch = s.identities.length > 1 && s.online;
    return Padding(
      padding: const EdgeInsets.only(top: 2, bottom: 4),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: PopupMenuButton<String>(
                  enabled: canSwitch,
                  tooltip: tr(context, '切换发件身份', 'Switch sender identity'),
                  position: PopupMenuPosition.under,
                  initialValue: s.actor,
                  onSelected: (name) async {
                    try {
                      await s.selectIdentity(name);
                    } catch (e) {
                      if (context.mounted) notice(context, e);
                    }
                  },
                  itemBuilder: (_) => [
                    for (final i in s.identities)
                      PopupMenuItem<String>(
                        value: i['name'],
                        child: Text(
                          i['name'] == s.device.endpoint.owner
                              ? tr(context, '我的消息', 'My messages')
                              : tr(
                                  context,
                                  '以 ${i["self"]} 发送',
                                  'Send as ${i["self"]}',
                                ),
                        ),
                      ),
                  ],
                  padding: EdgeInsets.zero,
                  child: Row(
                    children: [
                      Icon(
                        Icons.circle,
                        size: 9,
                        color: s.online ? teal : scheme.onSurfaceVariant,
                      ),
                      const SizedBox(width: 7),
                      Flexible(
                        child: Text(
                          s.personal ? s.label : peerLabel(s.address),
                          style: const TextStyle(
                            fontSize: 16,
                            fontWeight: FontWeight.w700,
                          ),
                          overflow: TextOverflow.ellipsis,
                        ),
                      ),
                      if (canSwitch)
                        const Icon(Icons.expand_more_rounded, size: 19),
                      const SizedBox(width: 6),
                      Flexible(
                        child: Text(
                          '${s.online ? pathLabel(context, s.connectionPath) : tr(context, "离线", "Offline")}${s.online && !s.writable ? tr(context, " · 只读", " · Read-only") : ""}',
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(
                            fontSize: 12,
                            color: scheme.onSurfaceVariant,
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              ),
              if (s.supportsThreads && s.peers.isNotEmpty)
                FilledButton.icon(
                  onPressed: s.canSend ? () => choose(context) : null,
                  icon: const Icon(Icons.add_rounded, size: 20),
                  label: const LocalizedText(
                    '新会话',
                    english: 'New conversation',
                  ),
                  style: FilledButton.styleFrom(
                    minimumSize: const Size(64, 42),
                    padding: const EdgeInsets.symmetric(horizontal: 14),
                  ),
                ),
              if (s.admin != null)
                IconButton(
                  tooltip: tr(context, '管理联系人', 'Manage contacts'),
                  icon: const Icon(Icons.person_add_alt_1_outlined),
                  onPressed: s.online ? () => openAdmin(context, s) : null,
                ),
            ],
          ),
          if (s.conversations.isEmpty)
            Padding(
              padding: const EdgeInsets.fromLTRB(4, 12, 4, 4),
              child: _EmptyContacts(s),
            ),
        ],
      ),
    );
  }
}

class _EmptyContacts extends StatelessWidget {
  const _EmptyContacts(this.session);
  final NodeSession session;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Icon(Icons.person_add_alt_1_outlined, color: teal),
        const SizedBox(width: 10),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              LocalizedText(
                '还没有联系人',
                english: 'No contacts yet',
                style: const TextStyle(fontWeight: FontWeight.w600),
              ),
              const SizedBox(height: 3),
              Text(
                tr(
                  context,
                  '在节点管理中添加 Agent 或好友，添加后就能从这里开始聊天。',
                  'Add an Agent or contact in Node management to start chatting here.',
                ),
                style: TextStyle(color: scheme.onSurfaceVariant, height: 1.4),
              ),
            ],
          ),
        ),
        if (session.admin != null)
          TextButton(
            onPressed: session.online
                ? () => openAdmin(context, session)
                : null,
            child: LocalizedText('管理', english: 'Manage'),
          ),
      ],
    );
  }
}

class _Avatar extends StatelessWidget {
  const _Avatar(this.peer, {this.unread = 0});
  final String peer;
  final int unread;
  @override
  Widget build(BuildContext context) {
    final room = peer.startsWith('#');
    const colors = [
      teal,
      Color(0xff536099),
      Color(0xff98522e),
      Color(0xff5f518b),
    ];
    final color = room
        ? Theme.of(context).colorScheme.onSurfaceVariant
        : colors[peer.split('/').last.codeUnitAt(0) % colors.length];
    return Badge.count(
      isLabelVisible: unread > 0,
      count: unread,
      backgroundColor: teal,
      child: Container(
        width: 46,
        height: 46,
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(15),
          color: color.withValues(alpha: .10),
        ),
        alignment: Alignment.center,
        child: room
            ? Icon(Icons.tag_rounded, color: color)
            : Text(
                peer.split('/').last[0].toUpperCase(),
                style: TextStyle(
                  color: color,
                  fontSize: 21,
                  fontWeight: FontWeight.w700,
                ),
              ),
      ),
    );
  }
}

/// One entry per contact, regardless of how many rounds or topics it has.
List<Widget> recentChats(NodeSession s) {
  int order(String peer) {
    final last = s.history[peer]?.events.lastOrNull;
    return last?['_seq'] ?? last?['createdAt'] ?? -1;
  }

  final peers = s.conversations..sort((a, b) => order(b).compareTo(order(a)));
  return [
    for (final peer in peers)
      _PeerTile(s, peer, key: ValueKey((s, s.address, peer))),
  ];
}

class _PeerTile extends StatelessWidget {
  const _PeerTile(this.s, this.peer, {super.key});
  final NodeSession s;
  final String peer;

  Future<void> browse(BuildContext context, String? id) async {
    final sender = s.address;
    final choice = await pickThread(context, s, peer, id);
    if (context.mounted &&
        choice != null &&
        sender == s.address &&
        s.conversations.contains(peer)) {
      openConversation(context, s, peer, initialThread: choice);
    }
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final page = s.history[peer];
    final messages = page?.events ?? const <Json>[];
    final threaded = s.supportsThreads && !peer.startsWith('#');
    final topics = threaded ? cachedTopics(s, peer) : const <String, Topic>{};
    final String? id = threaded
        ? (s.draftThreads(peer).lastOrNull ??
              (messages.lastOrNull == null
                  ? null
                  : workOf(messages.last)['threadId']))
        : null;
    final draft = s.draft(peer, id);
    final topic = topics[id];
    final last = threaded ? topic?.last : messages.lastOrNull;
    final unread = messages
        .where(
          (e) =>
              e['sender'] != s.address &&
              workTypeOf(e) != 'progress' &&
              !s.seen(peer, e),
        )
        .length;
    final partial = page?.before != null;
    final count = topics.length;
    final detail = threaded && (count > 0 || partial || draft != null);
    final preview = draft != null
        ? tr(
            context,
            '草稿 · ${compactLine(draft.text)}',
            'Draft · ${compactLine(draft.text)}',
          )
        : last == null
        ? tr(context, '发第一条消息', 'Send the first message')
        : '${last["sender"] == s.address ? tr(context, "我 · ", "Me · ") : ""}${compactLine(last["text"])}';
    return Card(
      clipBehavior: Clip.antiAlias,
      child: Column(
        children: [
          InkWell(
            onTap: () => openConversation(context, s, peer, initialThread: id),
            child: Padding(
              padding: const EdgeInsets.fromLTRB(14, 12, 14, 11),
              child: Row(
                children: [
                  _Avatar(peer, unread: unread),
                  const SizedBox(width: 14),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          children: [
                            Expanded(
                              child: Text(
                                peerLabel(peer),
                                style: const TextStyle(
                                  fontSize: 16,
                                  fontWeight: FontWeight.w700,
                                ),
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                              ),
                            ),
                            if (last != null)
                              Text(
                                eventTime(last),
                                style: TextStyle(
                                  fontSize: 12,
                                  color: scheme.onSurfaceVariant,
                                ),
                              ),
                          ],
                        ),
                        const SizedBox(height: 5),
                        Text(
                          preview,
                          style: TextStyle(
                            fontSize: 14,
                            color: draft != null
                                ? amber
                                : unread > 0
                                ? scheme.onSurface
                                : scheme.onSurfaceVariant,
                          ),
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            ),
          ),
          if (detail)
            Divider(
              height: 1,
              indent: 14,
              endIndent: 14,
              color: scheme.outlineVariant,
            ),
          if (detail)
            Padding(
              padding: const EdgeInsets.only(left: 16, right: 6),
              child: Row(
                children: [
                  Expanded(
                    child: Text(
                      _path(context, s, peer),
                      style: TextStyle(
                        fontSize: 12,
                        color: scheme.onSurfaceVariant,
                      ),
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
                  TextButton.icon(
                    onPressed: () => browse(context, id),
                    icon: const Icon(Icons.forum_outlined, size: 17),
                    label: Text(
                      partial || count == 0
                          ? tr(context, '历史会话', 'Session history')
                          : tr(context, '$count 个会话', '$count sessions'),
                    ),
                  ),
                ],
              ),
            ),
        ],
      ),
    );
  }
}
