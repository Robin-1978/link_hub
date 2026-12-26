import 'package:flutter/material.dart';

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
        child: _AgentUpgradeHint(node.label),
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

class _AgentUpgradeHint extends StatelessWidget {
  const _AgentUpgradeHint(this.label);
  final String label;

  @override
  Widget build(BuildContext context) => Text(
    '$label 需要升级 Node 才能打开工作区',
    style: TextStyle(color: Theme.of(context).colorScheme.onSurfaceVariant),
  );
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
  Future<void> develop() async {
    if (opening) return;
    setState(() => opening = true);
    try {
      if (!node.canSend) {
        notice(context, '节点离线，暂时无法打开工作区');
        return;
      }
      final source = widget.source;
      if (source == null) {
        notice(context, '在 ${node.label} 本机管理页打开「绑定 App」，为这台手机选择「开放开发项目」');
        return;
      }
      if (mounted) {
        await Navigator.of(
          context,
        ).push(MaterialPageRoute(builder: (_) => ProjectPicker(node, source)));
      }
    } catch (e) {
      if (mounted) notice(context, e);
    } finally {
      if (mounted) setState(() => opening = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final name = agentName(widget.name);
    final source = widget.source;
    final String? provider = source?['provider'] ?? widget.agent['provider'];
    final isOpenCode = (provider ?? widget.name) == 'opencode';
    final canDevelop = !opening && node.canSend && provider != null;
    final linkLabel = node.connecting
        ? '连接中'
        : !node.online
        ? '离线'
        : '${node.connectionPath}${node.writable ? '' : ' · 只读'}';
    final linkColor = node.connecting
        ? amber
        : !node.online
        ? scheme.outline
        : node.connectionPath == 'P2P 直连'
        ? teal
        : scheme.primary;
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
                color: isOpenCode
                    ? (Theme.of(context).brightness == Brightness.dark
                          ? const Color(0xff39345d)
                          : const Color(0xffebeafa))
                    : scheme.primaryContainer,
                borderRadius: BorderRadius.circular(14),
              ),
              child: Icon(
                isOpenCode ? Icons.code_rounded : Icons.terminal_rounded,
                color: isOpenCode ? const Color(0xff887fe0) : scheme.primary,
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
              ].join(' · '),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
            ),
            onTap: canDevelop ? develop : null,
            trailing: Tooltip(
              message: linkLabel,
              child: Semantics(
                label: linkLabel,
                child: Icon(Icons.circle, size: 11, color: linkColor),
              ),
            ),
          ),
        ],
      ),
    );
  }
}
