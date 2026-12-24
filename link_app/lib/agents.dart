import 'package:flutter/material.dart';

import 'conversation.dart';
import 'development.dart';
import 'identity.dart';
import 'project_picker.dart';
import 'session.dart';
import 'ui.dart';

/// The owner is always the sender here. Agent-to-agent roles are managed separately.
List<Widget> agentCards(NodeSession node) {
  final agents = {
    for (final a in node.identities)
      if (a['human'] == false) a['name'] as String: a,
  };
  return [
    if (node.canSend &&
        node.admin != null &&
        !node.admin!.containsKey('developmentSources') &&
        agents.values.any(
          (a) => a['runner'] == 'acp' || a['runner'] == 'codex',
        ))
      Padding(
        padding: const EdgeInsets.only(bottom: 8),
        child: Text(
          '请将 ${node.label} 的 Node 升级到 0.14.0，再打开开发项目',
          style: const TextStyle(color: muted),
        ),
      ),
    for (final entry in agents.entries)
      _AgentCard(
        node,
        entry.key,
        entry.value,
        node.sources.where((s) => s['agent'] == entry.key).firstOrNull,
        key: ValueKey((node, entry.key)),
      ),
  ];
}

class _AgentCard extends StatefulWidget {
  const _AgentCard(this.node, this.name, this.agent, this.source, {super.key});
  final NodeSession node;
  final String name;
  final Json agent;
  final Json? source;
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
    final source = widget.source;
    final String? provider = source?['provider'] ?? widget.agent['provider'];
    final isOpenCode = (provider ?? widget.name) == 'opencode';
    final hasChat =
        !opening &&
        (node.canSend ||
            (node.personal && node.conversations.contains(address)));
    final direct = (widget.agent['peers'] as List?)
        ?.where((p) => p['address'] == node.device.endpoint.address)
        .firstOrNull;
    final detail = !node.online
        ? '离线'
        : direct?['autoReply'] == false
        ? '自动回复已关'
        : widget.agent['automatic'] == false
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
                color: isOpenCode ? const Color(0xffebeafa) : pale,
                borderRadius: BorderRadius.circular(14),
              ),
              child: Icon(
                isOpenCode ? Icons.code_rounded : Icons.terminal_rounded,
                color: isOpenCode ? const Color(0xff554a9f) : teal,
              ),
            ),
            title: Text(
              name,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w700),
            ),
            subtitle: Text(
              [
                node.label,
                if (provider != null && provider != widget.name)
                  agentName(provider),
                detail,
              ].join(' · '),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
            ),
            onTap: hasChat ? chat : null,
            trailing: FilledButton.tonal(
              onPressed: hasChat ? chat : null,
              style: FilledButton.styleFrom(
                backgroundColor: pale,
                foregroundColor: teal,
                minimumSize: const Size(68, 42),
              ),
              child: const Text('聊天'),
            ),
          ),
          if (provider != null) ...[
            const Divider(indent: 16, endIndent: 16, height: 1),
            ListTile(
              leading: const Icon(Icons.folder_open_rounded, color: teal),
              title: const Text(
                '继续开发',
                style: TextStyle(color: teal, fontWeight: FontWeight.w600),
              ),
              subtitle: source == null
                  ? const Text('在电脑的「绑定 App」中开放开发项目')
                  : null,
              trailing: Icon(
                source == null
                    ? Icons.lock_outline_rounded
                    : Icons.chevron_right_rounded,
                color: muted,
              ),
              onTap: !node.canSend
                  ? null
                  : () {
                      if (source == null) {
                        notice(
                          context,
                          '在 ${node.label} 本机管理页打开「绑定 App」，为这台手机选择「开放开发项目」',
                        );
                        return;
                      }
                      Navigator.of(context).push(
                        MaterialPageRoute(
                          builder: (_) => ProjectPicker(node, source),
                        ),
                      );
                    },
            ),
          ],
        ],
      ),
    );
  }
}
