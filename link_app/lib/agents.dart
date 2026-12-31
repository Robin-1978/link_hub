import 'dart:math' show max;

import 'package:flutter/material.dart';

import 'development.dart';
import 'identity.dart';
import 'localization.dart';
import 'messages.dart';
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
    final transport = group.connecting
        ? tr(context, '连接中', 'Connecting')
        : group.online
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
  final state = agent['workSummary']?['item']?['state'];
  if (sessions.any((s) => s['pending'] != null) ||
      const {
        'waiting_approval',
        'input_required',
        'waiting_input',
        'blocked',
        'unknown',
      }.contains(state)) {
    return 2;
  }
  return state == 'running' ||
          agent['state'] == 'running' ||
          sessions.any((s) => s['state'] == 'running')
      ? 1
      : 0;
}

String _workLabel(BuildContext context, Json item) {
  final incoming = item['incoming'] == true;
  return switch (item['state']) {
    'input_required' => tr(context, '等本机答复', 'Local reply needed'),
    'waiting_input' => tr(context, '等对方答复', 'Awaiting peer'),
    'waiting_approval' =>
      incoming
          ? tr(context, '等本机审批', 'Local approval')
          : tr(context, '等对方审批', 'Peer approval'),
    'ready' =>
      incoming
          ? tr(context, '本机待接手', 'Local pickup')
          : tr(context, '对方待接手', 'Peer pickup'),
    'running' =>
      incoming
          ? tr(context, '本机执行中', 'Running here')
          : tr(context, '对方执行中', 'Running on peer'),
    _ => workStateLabel(context, item['state']),
  };
}

class _AgentCard extends StatefulWidget {
  const _AgentCard(this.node, this.name, this.agent, this.source, {super.key});
  final NodeSession node;
  final String name;
  final Json agent;
  final Json? source;
  Json? get recent =>
      node.projects.where((item) => item['agent'] == name).firstOrNull;
  Json? get work => agent['workSummary']?['item'];
  int get workCount => agent['workSummary']?['total'] ?? 0;
  int get activity =>
      max(recent?['updatedAt'] as int? ?? 0, work?['updatedAt'] as int? ?? 0);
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

  Future<void> showWork(Json item) async {
    final selected = widget.workCount == 1
        ? item
        : await showModalBottomSheet<Json>(
            context: context,
            useSafeArea: true,
            showDragHandle: true,
            builder: (_) => _WorkPicker(node, widget.name),
          );
    if (!mounted || selected == null || !node.canSend) return;
    await Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) => CasePage(
          node,
          selected['caseId'],
          selected['peer'],
          agent: widget.name,
        ),
      ),
    );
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
    final work = widget.work;
    final others = node.projects
        .where(
          (p) =>
              p['agent'] == widget.name &&
              p['id'] != recent?['id'] &&
              p['state'] == 'running',
        )
        .toList();
    final reviewing = recent?['pending'] != null;
    final status = node.connecting
        ? tr(context, '连接中', 'Connecting')
        : !node.online
        ? tr(context, '离线', 'Offline')
        : pathLabel(context, node.connectionPath);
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
              icon: Icons.play_circle_outline,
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
          if (work != null && node.canSend)
            _ActivityRow(
              icon: work['incoming'] == true
                  ? Icons.south_west
                  : Icons.north_east,
              label: tr(
                context,
                '协作 · ${peerLabel(work['peer'])}',
                peerLabel(work['peer']),
              ),
              status: _workLabel(context, work),
              count: widget.workCount,
              open: () => showWork(work),
            ),
        ],
      ),
    );
  }
}

class _ActivityRow extends StatelessWidget {
  const _ActivityRow({
    required this.icon,
    required this.label,
    required this.status,
    required this.open,
    this.count = 1,
  });
  final IconData icon;
  final String label, status;
  final int count;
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
            Icon(icon, size: 16, color: primary),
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
            if (count > 1)
              Padding(
                padding: const EdgeInsets.only(left: 6),
                child: Text(
                  '+${count - 1}',
                  style: style?.copyWith(color: primary),
                ),
              ),
            const Icon(Icons.chevron_right_rounded, size: 17),
          ],
        ),
      ),
    );
  }
}

class _WorkPicker extends StatefulWidget {
  const _WorkPicker(this.node, this.agent);
  final NodeSession node;
  final String agent;
  @override
  State<_WorkPicker> createState() => _WorkPickerState();
}

class _WorkPickerState extends State<_WorkPicker> {
  int offset = 0;
  late Future<Json> page = widget.node.listWork(widget.agent, 0);

  void load(int next) => setState(() {
    offset = next;
    page = widget.node.listWork(widget.agent, offset);
  });

  @override
  Widget build(BuildContext context) => FutureBuilder<Json>(
    future: page,
    builder: (context, result) {
      if (result.connectionState != ConnectionState.done) {
        return const Center(child: CircularProgressIndicator());
      }
      if (result.hasError) {
        return ListTile(
          title: Text(localizedError(context, result.error!)),
          trailing: IconButton(
            tooltip: tr(context, '重试', 'Retry'),
            icon: const Icon(Icons.refresh),
            onPressed: () => load(offset),
          ),
        );
      }
      final items = (result.data!['items'] as List).cast<Json>();
      return ListView(
        shrinkWrap: true,
        key: ValueKey(offset),
        children: [
          ListTile(
            title: Text(tr(context, '协作记录', 'Collaboration history')),
            subtitle: Text('${widget.node.label}/${widget.agent}'),
          ),
          if (offset > 0)
            TextButton(
              onPressed: () => load(0),
              child: Text(tr(context, '返回最新', 'Back to latest')),
            ),
          for (final item in items)
            ListTile(
              title: Text(
                item['title'],
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
              ),
              subtitle: Text(
                [
                  peerLabel(item['peer']),
                  _workLabel(context, item),
                  stamp(
                    DateTime.fromMillisecondsSinceEpoch(
                      item['updatedAt'] * 1000,
                    ),
                  ),
                ].join(' · '),
              ),
              trailing: const Icon(Icons.chevron_right_rounded),
              onTap: () => Navigator.pop(context, item),
            ),
          if (items.isEmpty)
            ListTile(title: Text(tr(context, '暂无可见记录', 'No visible records'))),
          if (result.data!['more'] == true && items.isNotEmpty)
            TextButton(
              onPressed: () => load(offset + items.length),
              child: Text(tr(context, '更多协作', 'More work')),
            ),
        ],
      );
    },
  );
}
