import 'dart:async';

import 'package:flutter/material.dart';

import 'development.dart';
import 'identity.dart';
import 'localization.dart';
import 'project_picker.dart';
import 'session.dart';
import 'ui.dart';
import 'workspace.dart';

/// A compact physical-Node boundary for the Workbench. Agent cards stay
/// underneath this header so similarly named agents on different machines
/// cannot look like one flat list.
class NodeSection extends StatelessWidget {
  const NodeSection(
    this.group, {
    required this.children,
    required this.pinned,
    required this.onTogglePin,
    super.key,
  });

  final NodeGroup group;
  final List<Widget> children;
  final bool pinned;
  final VoidCallback onTogglePin;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final statusColor = group.connecting
        ? scheme.tertiary
        : group.online
        ? scheme.primary
        : scheme.outline;
    final transport = group.online
        ? pathLabel(context, group.connectionPath)
        : tr(context, '离线', 'Offline');
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Divider(height: 1, color: scheme.outlineVariant),
        ListTile(
          contentPadding: const EdgeInsets.symmetric(horizontal: 4),
          dense: true,
          leading: Icon(Icons.dns_outlined, color: statusColor),
          title: Row(
            children: [
              Expanded(
                child: Text(
                  group.label,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(fontWeight: FontWeight.w700),
                ),
              ),
              if (pinned)
                Icon(Icons.push_pin_rounded, size: 16, color: scheme.primary),
            ],
          ),
          subtitle: Text(
            tr(
              context,
              '$transport · ${group.agentCount} Agent',
              '$transport · ${group.agentCount} Agent',
            ),
          ),
          trailing: PopupMenuButton<String>(
            tooltip: tr(context, '节点排序', 'Node order'),
            onSelected: (_) => onTogglePin(),
            itemBuilder: (context) => [
              PopupMenuItem(
                value: 'pin',
                child: Text(
                  pinned
                      ? tr(context, '取消置顶', 'Unpin Node')
                      : tr(context, '置顶节点', 'Pin Node'),
                ),
              ),
            ],
          ),
        ),
        for (var i = 0; i < children.length; i++) ...[
          if (i > 0) const SizedBox(height: 8),
          Padding(padding: const EdgeInsets.only(left: 12), child: children[i]),
        ],
      ],
    );
  }
}

/// The owner is always the sender here. Agent-to-agent roles are managed separately.
List<Widget> agentCards(NodeSession node) {
  return agentCardsForGroup(NodeGroup([node]));
}

/// Render one card per Agent identity while keeping all credentials belonging
/// to the same physical Node under one Node group. An administrator binding is
/// preferred because it can open every shared development source.
List<Widget> agentCardsForGroup(NodeGroup group) {
  final identities = <String, (NodeSession, Json)>{};
  for (final session in group.sessions) {
    for (final identity in session.visibleIdentities) {
      if (identity['human'] == true) continue;
      final address = identity['self'];
      if (address is! String) continue;
      final current = identities[address];
      if (current == null || _sessionRank(session) > _sessionRank(current.$1)) {
        identities[address] = (session, identity);
      }
    }
  }

  final entries = <(String, NodeSession, Json, Json?)>[];
  for (final entry in identities.entries) {
    final name = entry.value.$2['name'] as String;
    final sourceSession = group.sessions
        .where(
          (s) => s.online && s.sources.any((source) => source['agent'] == name),
        )
        .firstOrNull;
    final session =
        sourceSession ??
        group.sessions.where((s) => s.online).firstOrNull ??
        entry.value.$1;
    entries.add((
      name,
      session,
      entry.value.$2,
      session.sources.where((source) => source['agent'] == name).firstOrNull,
    ));
  }

  return [
    if (group.primary.canSend &&
        group.primary.admin != null &&
        !group.primary.admin!.containsKey('developmentSources') &&
        identities.values.any(
          (entry) =>
              entry.$2['runner'] == 'acp' || entry.$2['runner'] == 'codex',
        ))
      Padding(
        padding: const EdgeInsets.only(bottom: 8),
        child: _AgentUpgradeHint(group.label),
      ),
    for (final (name, session, identity, source) in entries)
      _AgentCard(
        session,
        name,
        identity,
        source,
        key: ValueKey((group.key, name)),
      ),
  ];
}

int _sessionRank(NodeSession session) {
  var rank = 0;
  if (session.online) rank += 1000;
  if (session.device.endpoint.admin) rank += 100;
  if (session.writable) rank += 10;
  return rank;
}

class _AgentUpgradeHint extends StatelessWidget {
  const _AgentUpgradeHint(this.label);
  final String label;

  @override
  Widget build(BuildContext context) => Text(
    tr(
      context,
      '$label 尚未发现可用的本机 Agent 客户端',
      'No usable native Agent client was found on $label',
    ),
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
  Json? get recentSession =>
      node.projects.where((item) => item['agent'] == widget.name).firstOrNull;

  Future<void> develop() async {
    if (opening) return;
    setState(() => opening = true);
    try {
      final source = widget.source;
      if (!node.canSend || source == null) {
        final primary = node.sources
            .where((s) => s['provider'] == widget.agent['provider'])
            .firstOrNull?['agent'];
        final reason = !node.online
            ? tr(
                context,
                '节点离线，连接后再打开工作区',
                'Reconnect the Node to open a workspace.',
              )
            : !node.writable
            ? tr(context, '当前设备只读', 'This device has read-only access.')
            : primary != null
            ? tr(
                context,
                '请从 $primary 打开该客户端的工作区',
                'Open this client through $primary.',
              )
            : widget.agent['runner'] == null
            ? tr(
                context,
                '在 ${node.label} 电脑打开 Node 网页，选择 ${widget.name}，点击「接入客户端」。',
                'On ${node.label}, open the Node console, select ${widget.name} and choose Connect client.',
              )
            : tr(
                context,
                '请在 ${node.label} 检查客户端安装路径和登录状态。',
                'Check the client path and sign-in on ${node.label}.',
              );
        notice(context, reason);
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

  Future<void> resumeRecent() async {
    final recent = recentSession;
    if (opening || recent == null || !node.canSend) return;
    setState(() => opening = true);
    try {
      if (mounted) {
        await Navigator.of(context).push(
          MaterialPageRoute(builder: (_) => DevelopmentPage(node, recent)),
        );
      }
    } finally {
      if (mounted) setState(() => opening = false);
    }
  }

  Future<void> chooseSession() async {
    if (opening || !node.canSend || widget.source == null) return;
    await Navigator.of(context).push(
      MaterialPageRoute(builder: (_) => ProjectPicker(node, widget.source!)),
    );
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final name = agentName(widget.name);
    final source = widget.source;
    final String? provider = source?['provider'] ?? widget.agent['provider'];
    final isOpenCode = (provider ?? widget.name) == 'opencode';
    final canDevelop = !opening && node.canSend && source != null;
    final running = widget.agent['state'] == 'running';
    final agentState = running
        ? tr(context, '运行中', 'Working')
        : tr(context, '空闲', 'Idle');
    final linkLabel = node.connecting
        ? tr(context, '连接中', 'Connecting')
        : !node.online
        ? tr(context, '离线', 'Offline')
        : '${pathLabel(context, node.connectionPath)}${node.writable ? '' : tr(context, ' · 只读', ' · Read-only')}';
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
                if (node.online && source == null)
                  widget.agent['runner'] == null
                      ? tr(context, '待接入客户端', 'Connect client')
                      : tr(context, '工作区不可用', 'Workspace unavailable')
                else
                  node.label,
                if (provider != null && provider != widget.name)
                  agentName(provider),
              ].join(' · '),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
            ),
            onTap: opening ? null : develop,
            trailing: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Tooltip(
                  message: linkLabel,
                  child: Semantics(
                    label: '$agentState · $linkLabel',
                    child: node.online && source == null
                        ? Icon(
                            Icons.info_outline,
                            size: 19,
                            color: scheme.onSurfaceVariant,
                          )
                        : Icon(Icons.circle, size: 11, color: linkColor),
                  ),
                ),
                if (recentSession != null)
                  IconButton(
                    onPressed: canDevelop ? resumeRecent : null,
                    icon: const Icon(Icons.play_arrow_rounded, size: 20),
                    tooltip: tr(context, '继续最近会话', 'Resume recent session'),
                    visualDensity: VisualDensity.compact,
                    padding: const EdgeInsets.all(4),
                  ),
                if (canDevelop)
                  PopupMenuButton<String>(
                    padding: EdgeInsets.zero,
                    tooltip: tr(context, '工作会话', 'Work sessions'),
                    onSelected: (value) {
                      if (value == 'recent') {
                        unawaited(resumeRecent());
                      } else {
                        unawaited(chooseSession());
                      }
                    },
                    itemBuilder: (context) => [
                      if (recentSession != null)
                        PopupMenuItem(
                          value: 'recent',
                          child: Text(
                            tr(context, '继续最近会话', 'Resume recent session'),
                          ),
                        ),
                      PopupMenuItem(
                        value: 'choose',
                        child: Text(
                          tr(context, '选择其他会话', 'Choose another session'),
                        ),
                      ),
                    ],
                  ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
