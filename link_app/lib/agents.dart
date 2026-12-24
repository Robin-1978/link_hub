import 'package:flutter/material.dart';

import 'conversation.dart';
import 'development.dart';
import 'identity.dart';
import 'session.dart';
import 'ui.dart';

/// The owner is always the sender here. Agent-to-agent roles are managed separately.
List<Widget> agentCards(NodeSession node) {
  final agents = {
    for (final a in node.identities)
      if (a['human'] == false) a['name'] as String: a,
  };
  final names = {
    ...agents.keys,
    for (final s in node.projects) s['provider'] as String,
  };
  return [
    for (final name in names)
      _AgentCard(
        node,
        name,
        agents[name],
        node.projects.where((s) => s['provider'] == name).toList(),
        key: ValueKey((node, name)),
      ),
  ];
}

class _AgentCard extends StatefulWidget {
  const _AgentCard(
    this.node,
    this.name,
    this.agent,
    this.projects, {
    super.key,
  });
  final NodeSession node;
  final String name;
  final Json? agent;
  final List<Json> projects;
  @override
  State<_AgentCard> createState() => _AgentCardState();
}

class _AgentCardState extends State<_AgentCard> {
  bool opening = false;
  NodeSession get node => widget.node;
  String get address => '${node.label}/${widget.name}';

  Future<void> chat() async {
    if (opening) return;
    setState(() => opening = true);
    try {
      if (!node.personal) await node.selectIdentity(node.device.endpoint.owner);
      if (!mounted || !node.personal) return;
      if (!node.conversations.contains(address)) {
        if (!node.canSend) return notice(context, '节点离线，暂时无法联系');
        await node.manage('local', {
          'name': node.device.endpoint.owner,
          'other': widget.name,
        });
      }
      if (!mounted) return;
      if (!node.personal || !node.conversations.contains(address)) {
        return notice(context, '正在同步联系人，请稍后再试');
      }
      openConversation(context, node, address);
    } catch (e) {
      if (mounted) notice(context, e);
    } finally {
      if (mounted) setState(() => opening = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final name = agentName(widget.name);
    final projectOnly = widget.agent == null;
    final hasChat =
        !projectOnly &&
        !opening &&
        (node.canSend ||
            (node.personal && node.conversations.contains(address)));
    final direct = (widget.agent?['peers'] as List?)
        ?.where((p) => p['address'] == node.device.endpoint.address)
        .firstOrNull;
    final detail = !node.online
        ? '离线'
        : projectOnly
        ? '开发会话'
        : direct?['autoReply'] == false
        ? '自动回复已关'
        : widget.agent?['automatic'] == false
        ? '仅收信'
        : '在线';
    return Card(
      clipBehavior: Clip.antiAlias,
      child: Column(
        children: [
          ListTile(
            contentPadding: const EdgeInsets.symmetric(
              vertical: 6,
              horizontal: 16,
            ),
            leading: Container(
              height: 44,
              width: 44,
              decoration: BoxDecoration(
                color: widget.name == 'opencode'
                    ? const Color(0xffebeafa)
                    : pale,
                borderRadius: BorderRadius.circular(14),
              ),
              child: Icon(
                widget.name == 'opencode'
                    ? Icons.code_rounded
                    : Icons.terminal_rounded,
                color: widget.name == 'opencode'
                    ? const Color(0xff554a9f)
                    : teal,
              ),
            ),
            title: Text(
              name,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w700),
            ),
            subtitle: Text(
              '${node.label} · $detail',
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
            ),
            onTap: hasChat ? chat : null,
            trailing: projectOnly
                ? null
                : FilledButton.tonal(
                    onPressed: hasChat ? chat : null,
                    style: FilledButton.styleFrom(
                      backgroundColor: pale,
                      foregroundColor: teal,
                      minimumSize: const Size(68, 42),
                    ),
                    child: const Text('聊天'),
                  ),
          ),
          for (final project in widget.projects) ...[
            const Divider(indent: 16, endIndent: 16, height: 1),
            ListTile(
              leading: const Icon(Icons.folder_open_rounded, color: muted),
              title: Text(
                project['title'],
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
              ),
              trailing: const Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Text(
                    '继续开发',
                    style: TextStyle(color: teal, fontWeight: FontWeight.w600),
                  ),
                  Icon(Icons.chevron_right_rounded, color: teal),
                ],
              ),
              onTap: node.canSend
                  ? () => Navigator.of(context).push(
                      MaterialPageRoute(
                        builder: (_) => DevelopmentPage(node, project),
                      ),
                    )
                  : null,
            ),
          ],
        ],
      ),
    );
  }
}
