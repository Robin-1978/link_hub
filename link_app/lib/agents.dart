import 'package:flutter/material.dart';

import 'development.dart';
import 'identity.dart';
import 'localization.dart';
import 'project_picker.dart';
import 'session.dart';
import 'ui.dart';
import 'workspace.dart';

String nodeConnectionLabel(BuildContext context, NodeSession node) {
  if (node.connecting) return tr(context, '连接中', 'Connecting');
  if (node.reconnecting) return tr(context, '重连中', 'Reconnecting');
  if (!node.online) return tr(context, '离线', 'Offline');
  final path = pathLabel(context, node.connectionPath);
  return node.syncDelayed
      ? tr(context, '$path · 同步延迟', '$path · Sync delayed')
      : path;
}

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
    final session = group.statusSession;
    final statusColor =
        session.connecting || session.reconnecting || session.syncDelayed
        ? scheme.tertiary
        : group.online
        ? scheme.primary
        : scheme.outline;
    final transport = nodeConnectionLabel(context, session);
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
              const SizedBox(width: 6),
              Text(
                transport,
                style: TextStyle(fontSize: 12, color: statusColor),
              ),
            ],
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
          children[i],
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
  // NodeGroup already ranks online administrator bindings first.
  final cards = <String, _AgentCard>{};
  for (final session in group.sessions) {
    for (final identity in session.visibleIdentities) {
      if (identity['human'] == true || identity['self'] is! String) continue;
      final name = identity['name'] as String;
      final source = session.sources
          .where((s) => s['agent'] == name)
          .firstOrNull;
      if (!cards.containsKey(name) ||
          (session.online && source != null && cards[name]!.source == null)) {
        cards[name] = _AgentCard(
          session,
          name,
          identity,
          source,
          key: ValueKey((group.key, name)),
        );
      }
    }
  }
  return cards.values.toList()..sort((a, b) {
    final byState = b.priority.compareTo(a.priority);
    if (byState != 0) return byState;
    final byTime = b.activity.compareTo(a.activity);
    return byTime != 0 ? byTime : a.name.compareTo(b.name);
  });
}

// The card and Node order use the same set of active sessions. Only the
// recent session controls the title, adjacent badge and resume target.
int agentPriority(NodeSession node, Json agent) {
  if (!node.online) return 0;
  final sessions = node.projects.where(
    (item) => item['agent'] == agent['name'],
  );
  if (sessions.any((s) => s['pending'] != null)) return 2;
  return sessions.any((s) => s['state'] == 'running') ? 1 : 0;
}

class _AgentCard extends StatefulWidget {
  const _AgentCard(this.node, this.name, this.agent, this.source, {super.key});
  final NodeSession node;
  final String name;
  final Json agent;
  final Json? source;
  Json? get recent =>
      node.projects.where((item) => item['agent'] == name).firstOrNull;
  int get activity => recent?['updatedAt'] as int? ?? 0;
  int get priority => agentPriority(node, agent);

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

  Future<void> resume(Json session) async {
    if (opening || !node.canSend) return;
    setState(() => opening = true);
    try {
      await Navigator.of(
        context,
      ).push(MaterialPageRoute(builder: (_) => DevelopmentPage(node, session)));
    } finally {
      if (mounted) setState(() => opening = false);
    }
  }

  Future<void> openOther(List<Json> others) async {
    final chosen = others.length == 1
        ? others.single
        : await showModalBottomSheet<Json>(
            context: context,
            useSafeArea: true,
            showDragHandle: true,
            builder: (sheet) => ListView(
              shrinkWrap: true,
              children: [
                for (final session in others)
                  ListTile(
                    leading: const Icon(Icons.play_arrow_rounded),
                    title: Text(sessionTitle(session)),
                    onTap: () => Navigator.pop(sheet, session),
                  ),
              ],
            ),
          );
    if (mounted && chosen != null) await resume(chosen);
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final source = widget.source;
    final String? provider = source?['provider'] ?? widget.agent['provider'];
    final recent = widget.recent;
    final others = node.projects
        .where(
          (p) =>
              p['agent'] == widget.name &&
              p['id'] != recent?['id'] &&
              p['state'] == 'running',
        )
        .toList();
    final reviewing = recent?['pending'] != null;
    final status = nodeConnectionLabel(context, node);
    final subtitle = node.online && widget.agent['state'] == 'unavailable'
        ? tr(
            context,
            '后台协作已停止，请在电脑上检查',
            'Background worker stopped. Check the computer.',
          )
        : node.online && source == null
        ? widget.agent['runner'] == null
              ? tr(context, '待接入客户端', 'Connect client')
              : tr(context, '工作区不可用', 'Workspace unavailable')
        : recent != null
        ? sessionTitle(recent)
        : provider != null && provider != widget.name
        ? agentName(provider)
        : tr(context, '选择工作区', 'Choose workspace');
    return Card(
      clipBehavior: Clip.antiAlias,
      child: Column(
        children: [
          ListTile(
            contentPadding: const EdgeInsets.only(left: 14, right: 6),
            horizontalTitleGap: 12,
            leading: Tooltip(
              message: status,
              child: Container(
                height: 38,
                width: 38,
                decoration: BoxDecoration(
                  color: scheme.surfaceContainerHighest,
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Icon(
                  provider == 'opencode'
                      ? Icons.code_rounded
                      : Icons.terminal_rounded,
                  color: node.online ? scheme.primary : scheme.outline,
                  size: 22,
                ),
              ),
            ),
            title: Row(
              children: [
                Expanded(
                  child: Text(
                    agentName(widget.name),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(
                      fontSize: 16,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                ),
                if (node.online && (reviewing || recent?['state'] == 'running'))
                  BadgeText(
                    reviewing
                        ? tr(context, '待确认', 'Review')
                        : tr(context, '进行中', 'Running'),
                  ),
              ],
            ),
            subtitle: Tooltip(
              message: subtitle,
              child: Text(
                subtitle,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
              ),
            ),
            onTap: opening ? null : develop,
            trailing: recent != null && node.canSend && source != null
                ? IconButton(
                    onPressed: opening ? null : () => resume(recent),
                    icon: Icon(Icons.play_arrow_rounded, color: scheme.primary),
                    tooltip: tr(context, '继续最近会话', 'Resume recent session'),
                  )
                : Padding(
                    padding: const EdgeInsets.only(right: 12),
                    child: Icon(
                      source == null || !node.canSend
                          ? Icons.info_outline
                          : Icons.chevron_right_rounded,
                      size: 20,
                    ),
                  ),
          ),
          if (others.isNotEmpty && node.canSend)
            _ActivityRow(
              label: others.length == 1
                  ? sessionTitle(others.single)
                  : tr(context, '其他会话', 'Other sessions'),
              status: tr(
                context,
                '另有 ${others.length} 个运行中',
                '${others.length} more running',
              ),
              open: () => openOther(others),
            ),
        ],
      ),
    );
  }
}

class _ActivityRow extends StatelessWidget {
  const _ActivityRow({
    required this.label,
    required this.status,
    required this.open,
  });
  final String label, status;
  final VoidCallback open;

  @override
  Widget build(BuildContext context) {
    final style = Theme.of(context).textTheme.bodySmall;
    final primary = Theme.of(context).colorScheme.primary;
    return InkWell(
      onTap: open,
      child: Padding(
        padding: const EdgeInsets.fromLTRB(14, 8, 16, 12),
        child: Row(
          children: [
            Icon(Icons.play_circle_outline, size: 16, color: primary),
            const SizedBox(width: 8),
            Expanded(
              child: Text(
                label,
                style: style,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
              ),
            ),
            const SizedBox(width: 6),
            ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 118),
              child: Text(
                status,
                style: style,
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
              ),
            ),
            const Icon(Icons.chevron_right_rounded, size: 17),
          ],
        ),
      ),
    );
  }
}
