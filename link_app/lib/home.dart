import 'dart:async';

import 'package:flutter/material.dart';

import 'admin.dart';
import 'agents.dart';
import 'appearance.dart';
import 'binding_page.dart';
import 'brand.dart';
import 'cache.dart';
import 'inbox.dart';
import 'conversation.dart';
import 'development.dart';
import 'project_prompt.dart';
import 'identity.dart';
import 'session.dart';
import 'ui.dart';
import 'update_button.dart';
import 'workspace.dart';

class Home extends StatefulWidget {
  const Home({super.key, required this.appearance});
  final AppearanceController appearance;
  @override
  State<Home> createState() => _HomeState();
}

class _HomeState extends State<Home> with WidgetsBindingObserver {
  final workspace = Workspace();
  int tab = 0;
  static const titles = ['工作台', '节点'];

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    unawaited(workspace.load());
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed && !workspace.loading) {
      unawaited(workspace.refresh());
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    workspace.dispose();
    super.dispose();
  }

  Future<void> bind() async {
    final ok = await Navigator.of(
      context,
    ).push<bool>(MaterialPageRoute(builder: (_) => BindingPage(workspace)));
    if (!mounted || ok == null) return;
    setState(() => tab = ok ? 0 : 1);
    if (ok) notice(context, '绑定成功');
  }

  Future<void> forget(NodeSession session) async {
    final confirm = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('移除本机绑定？'),
        content: Text(
          '将从手机删除 ${session.address} 的设备凭据和本次会话记录。请同时在所属节点控制台撤销授权。',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('取消'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('移除绑定'),
          ),
        ],
      ),
    );
    if (confirm != true || !mounted) return;
    try {
      await workspace.forget(session);
    } catch (e) {
      if (mounted) notice(context, '无法清除凭据，请重试');
    }
  }

  Future<void> cacheSettings() async {
    final selection = await showModalBottomSheet<int>(
      context: context,
      showDragHandle: true,
      builder: (context) => SafeArea(
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              const ListTile(
                title: Text('本地缓存'),
                subtitle: Text(
                  '按消息最后变化时间保留，最多每个联系人或房间 100 条。只清理手机副本，保留节点历史、已读标记和绑定。',
                ),
              ),
              for (final days in retentionOptions)
                ListTile(
                  title: Text(days == 0 ? '不保存消息到手机' : '保留 $days 天'),
                  trailing: workspace.retention == days
                      ? const Icon(Icons.check, color: teal)
                      : null,
                  onTap: () => Navigator.pop(context, days),
                ),
              ListTile(
                leading: const Icon(Icons.delete_outline),
                title: const Text('立即清理本地缓存'),
                onTap: () => Navigator.pop(context, -1),
              ),
            ],
          ),
        ),
      ),
    );
    if (!mounted || selection == null) return;
    try {
      await workspace.cachePolicy(
        selection < 0 ? workspace.retention : selection,
        clear: selection < 0,
      );
      if (mounted) notice(context, selection < 0 ? '已清理手机缓存' : '已更新缓存期限');
    } catch (_) {
      if (mounted) notice(context, '无法更新本地缓存，请重试');
    }
  }

  Future<void> appearanceSettings() async {
    final choice = await showModalBottomSheet<AppAppearance>(
      context: context,
      showDragHandle: true,
      builder: (context) => SafeArea(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const ListTile(
              title: Text('外观'),
              subtitle: Text('默认跟随手机系统的浅色或深色设置。'),
            ),
            for (final option in AppAppearance.values)
              ListTile(
                leading: Icon(option.icon),
                title: Text(option.label),
                trailing: widget.appearance.value == option
                    ? const Icon(Icons.check, color: teal)
                    : null,
                onTap: () => Navigator.pop(context, option),
              ),
          ],
        ),
      ),
    );
    if (!mounted || choice == null) return;
    try {
      await widget.appearance.set(choice);
      if (mounted) setState(() {});
    } catch (_) {
      if (mounted) notice(context, '无法保存外观设置，请重试');
    }
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: workspace,
    builder: (context, _) {
      final sessions = workspace.sessions;
      final empty = sessions.isEmpty;
      final inbox = empty ? null : Inbox(sessions);
      final workCount = inbox?.pending ?? 0;
      return Scaffold(
        appBar: AppBar(
          title: Row(
            children: [
              const BrandMark(size: 30),
              const SizedBox(width: 10),
              Text(empty ? 'Link App' : titles[tab]),
            ],
          ),
          actions: [
            UpdateButton(bound: sessions.any((s) => !s.device.pending)),
            if (!empty || workspace.warning != null)
              IconButton(
                onPressed: workspace.refresh,
                icon: const Icon(Icons.refresh),
                tooltip: '刷新',
              ),
            if (!empty)
              IconButton(
                onPressed: bind,
                icon: const Icon(Icons.add_link_rounded),
                tooltip: '绑定节点',
              ),
            const SizedBox(width: 8),
          ],
        ),
        body: SafeArea(
          child: workspace.loading
              ? const Center(child: CircularProgressIndicator())
              : RefreshIndicator(
                  onRefresh: workspace.refresh,
                  child: PageList(
                    children: [
                      if (workspace.warning case final String warning)
                        StatusBanner(warning, icon: Icons.lock_outline_rounded),
                      if (empty) ...[
                        const SizedBox(height: 28),
                        const _Welcome(),
                        const SizedBox(height: 8),
                        FilledButton.icon(
                          onPressed: bind,
                          icon: const Icon(Icons.add_link),
                          label: const Text('绑定第一个节点'),
                        ),
                        Center(
                          child: Text(
                            '仅连接你信任的节点',
                            style: TextStyle(
                              color: Theme.of(
                                context,
                              ).colorScheme.onSurfaceVariant,
                            ),
                          ),
                        ),
                      ] else if (tab == 0)
                        ..._desk(sessions, inbox)
                      else ...[
                        for (final s in sessions) _NodeCard(s, () => forget(s)),
                        Card(
                          child: ListTile(
                            leading: const Icon(
                              Icons.storage_rounded,
                              color: teal,
                            ),
                            title: const Text('本地缓存'),
                            subtitle: Text(
                              workspace.retention == 0
                                  ? '不保存消息到手机'
                                  : '加密保存 ${workspace.retention} 天',
                            ),
                            trailing: const Icon(Icons.chevron_right),
                            onTap: cacheSettings,
                          ),
                        ),
                        Card(
                          child: ListTile(
                            leading: Icon(widget.appearance.value.icon),
                            title: const Text('外观'),
                            subtitle: Text(widget.appearance.value.label),
                            trailing: const Icon(Icons.chevron_right),
                            onTap: appearanceSettings,
                          ),
                        ),
                        OutlinedButton.icon(
                          onPressed: bind,
                          icon: const Icon(Icons.add),
                          label: const Text('绑定其他节点'),
                        ),
                      ],
                    ],
                  ),
                ),
        ),
        bottomNavigationBar: empty
            ? null
            : NavigationBar(
                selectedIndex: tab,
                onDestinationSelected: (i) => setState(() => tab = i),
                destinations: [
                  NavigationDestination(
                    icon: _NavIcon(Icons.dashboard_outlined, workCount),
                    selectedIcon: _NavIcon(Icons.dashboard, workCount),
                    label: '工作台',
                  ),
                  const NavigationDestination(
                    icon: Icon(Icons.dns_outlined),
                    selectedIcon: Icon(Icons.dns),
                    label: '节点',
                  ),
                ],
              ),
      );
    },
  );

  List<Widget> _desk(List<NodeSession> sessions, [Inbox? current]) {
    final scheme = Theme.of(context).colorScheme;
    final inbox = current ?? Inbox(sessions);
    List<Widget> tiles(List<Activity> items) => [
      for (final (s, p, e) in items.take(10)) _Activity(s, p, e),
    ];
    String activityKey(Activity item) =>
        '${item.$1.address}|${item.$2}|${item.$3["eventId"]}';
    final displayed = {
      ...inbox.attention.map(activityKey),
      ...inbox.unread.map(activityKey),
    };
    final recent = inbox.recent
        .where((item) => !displayed.contains(activityKey(item)))
        .take(8)
        .toList();

    final agents = sessions.expand(agentCards).toList();
    final needsAction = inbox.pending > 0 || inbox.attention.isNotEmpty;
    return [
      _DeskSummary(
        nodes: sessions.length,
        online: sessions.where((s) => s.online).length,
        agents: agents.length,
        attention: inbox.pending + inbox.attention.length,
      ),
      if (needsAction) const Section('需要处理'),
      for (final (s, route) in inbox.collaborations)
        CollaborationCard(s, route),
      for (final (s, share) in inbox.requests) _ProjectRequestCard(s, share),
      for (final s in inbox.approvals)
        Card(
          child: ListTile(
            leading: const Icon(Icons.person_add_alt, color: teal),
            title: Text('${s.pairing["peer"]} 请求建立联系'),
            subtitle: Text('${s.label} · 查看申请'),
            trailing: const Icon(Icons.chevron_right),
            onTap: () => openAdmin(context, s),
          ),
        ),
      if (inbox.attention.isNotEmpty) ...[
        const Section('需要核对'),
        ...tiles(inbox.attention),
      ],
      if (agents.isNotEmpty) ...[
        const Section('Agent'),
        ...agents,
      ] else if (sessions.any((s) => s.online))
        ListTile(
          title: const Text('查看会话'),
          trailing: const Icon(Icons.chevron_right_rounded),
          onTap: () => setState(() => tab = 1),
        ),
      if (sessions.any((s) => !s.online))
        const StatusBanner('有节点离线，当前显示最近同步内容。', icon: Icons.cloud_off_outlined),
      if (inbox.attention.isNotEmpty || inbox.unread.isNotEmpty)
        Row(
          children: [
            Expanded(
              child: Text(
                '${inbox.attention.length + inbox.unread.length} 项未读',
                style: const TextStyle(fontWeight: FontWeight.w600),
              ),
            ),
            TextButton.icon(
              onPressed: inbox.markAll,
              icon: const Icon(Icons.done_all, size: 18),
              label: const Text('全部已读'),
            ),
          ],
        ),
      if (inbox.unread.isNotEmpty) ...[
        const Section('未读动态'),
        ...tiles(inbox.unread),
      ],
      if (recent.isNotEmpty) ...[const Section('最近动态'), ...tiles(recent)],
      if (inbox.pending == 0 && inbox.unread.isEmpty)
        Row(
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            Icon(
              Icons.done_all_rounded,
              size: 18,
              color: scheme.onSurfaceVariant,
            ),
            SizedBox(width: 6),
            Text('已全部处理', style: TextStyle(color: scheme.onSurfaceVariant)),
          ],
        ),
    ];
  }
}

class _DeskSummary extends StatelessWidget {
  const _DeskSummary({
    required this.nodes,
    required this.online,
    required this.agents,
    required this.attention,
  });
  final int nodes, online, agents, attention;

  @override
  Widget build(BuildContext context) {
    final ready = online > 0;
    final scheme = Theme.of(context).colorScheme;
    return Card(
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 11),
        child: Row(
          children: [
            Icon(
              ready ? Icons.bolt_rounded : Icons.cloud_off_outlined,
              size: 22,
              color: ready ? scheme.primary : scheme.tertiary,
            ),
            const SizedBox(width: 9),
            Expanded(
              child: Text(
                '${ready ? "在线" : "离线"} · $online/$nodes 节点 · $agents Agent',
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(
                  fontSize: 14,
                  fontWeight: FontWeight.w700,
                ),
              ),
            ),
            if (attention > 0)
              StatusPill(
                '$attention 待处理',
                color: amber,
                icon: Icons.notifications_active_outlined,
              )
            else
              Icon(
                Icons.done_all_rounded,
                size: 19,
                color: scheme.onSurfaceVariant,
              ),
          ],
        ),
      ),
    );
  }
}

class _NavIcon extends StatelessWidget {
  const _NavIcon(this.icon, this.count);
  final IconData icon;
  final int count;

  @override
  Widget build(BuildContext context) => Badge.count(
    count: count > 99 ? 99 : count,
    isLabelVisible: count > 0,
    child: Icon(icon),
  );
}

class _ProjectRequestCard extends StatefulWidget {
  const _ProjectRequestCard(this.node, this.share);
  final NodeSession node;
  final Json share;

  @override
  State<_ProjectRequestCard> createState() => _ProjectRequestCardState();
}

class _ProjectRequestCardState extends State<_ProjectRequestCard> {
  bool loading = false;

  Future<void> open() async {
    if (loading) return;
    setState(() => loading = true);
    try {
      final result = await widget.node.project(widget.share['id']);
      final prompt = result['prompt'] as Json?;
      if (!mounted) return;
      if (prompt == null) {
        notice(context, '请求已经处理或连接已断开');
      } else {
        await showProjectPrompt(context, widget.node, widget.share, prompt);
      }
    } catch (_) {
      if (mounted) notice(context, '无法读取请求，请稍后重试');
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  @override
  Widget build(BuildContext context) => Card(
    child: ListTile(
      leading: const Icon(Icons.front_hand_outlined, color: amber),
      title: Text('${agentName(widget.share["provider"])} 等你确认'),
      subtitle: Text('${widget.node.label} · ${widget.share["title"]}'),
      trailing: FilledButton.tonal(
        onPressed: loading ? null : open,
        child: Text(loading ? '读取中' : '处理'),
      ),
      onTap: loading ? null : open,
    ),
  );
}

class _Welcome extends StatelessWidget {
  const _Welcome();
  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(24),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const BrandMark(size: 72),
            const SizedBox(height: 24),
            Text(
              '连接你的节点',
              style: Theme.of(
                context,
              ).textTheme.headlineMedium?.copyWith(fontWeight: FontWeight.bold),
            ),
            const SizedBox(height: 12),
            Text(
              '尚未配置 Hub。扫码后从你的 Node 获取连接地址，以后打开 App 自动重连。',
              style: TextStyle(
                color: scheme.onSurfaceVariant,
                height: 1.6,
                fontSize: 16,
              ),
            ),
            const SizedBox(height: 20),
            const Divider(),
            for (final (icon, title) in const [
              (
                Icons.desktop_windows_outlined,
                '打开本机网页「绑定 App」，或运行 link_node bind-app',
              ),
              (Icons.qr_code_scanner, '用手机扫描网页或终端二维码'),
              (Icons.fingerprint, '核对双方指纹，在电脑上确认'),
            ])
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 12),
                child: Row(
                  children: [
                    Icon(icon, color: scheme.primary),
                    const SizedBox(width: 14),
                    Expanded(child: Text(title)),
                  ],
                ),
              ),
          ],
        ),
      ),
    );
  }
}

class _Activity extends StatelessWidget {
  const _Activity(this.session, this.peer, this.event);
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
    final label = bad ? deliveries[event['delivery']] : kinds[event['kind']];
    final attachments = (event['attachments'] as List?)?.cast<Json>() ?? const [];
    return Card(
      child: ListTile(
        contentPadding: const EdgeInsets.symmetric(vertical: 6, horizontal: 16),
        title: Row(
          children: [
            BadgeText(
              label ?? '事件',
              color: bad || event['kind'] == 'blocked' ? amber : teal,
            ),
            const SizedBox(width: 8),
            Expanded(
              child: Text(peer, maxLines: 1, overflow: TextOverflow.ellipsis),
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
                        '${attachments.length} 个附件 · 打开会话查看',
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
                '${session.personal ? session.label : session.address} · ${eventTime(event)}',
                style: TextStyle(
                  color: Theme.of(context).colorScheme.onSurfaceVariant,
                  fontSize: 12,
                ),
              ),
            ],
          ),
        ),
        trailing: const Icon(Icons.chevron_right),
        onTap: () {
          openConversation(context, session, peer, focus: event);
        },
      ),
    );
  }
}

class _NodeCard extends StatelessWidget {
  const _NodeCard(this.session, this.remove);
  final NodeSession session;
  final VoidCallback remove;
  @override
  Widget build(BuildContext context) {
    final d = session.device;
    final scheme = Theme.of(context).colorScheme;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(
                  Icons.dns_rounded,
                  color: session.online ? teal : scheme.onSurfaceVariant,
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Text(
                    session.label,
                    style: const TextStyle(
                      fontWeight: FontWeight.bold,
                      fontSize: 17,
                    ),
                  ),
                ),
                BadgeText(
                  d.pending
                      ? '待核对'
                      : session.online
                      ? session.connectionPath
                      : '离线',
                  color: session.online ? teal : amber,
                ),
              ],
            ),
            const SizedBox(height: 10),
            Text(
              d.endpoint.hub,
              style: TextStyle(color: scheme.onSurfaceVariant),
            ),
            Text(
              '${d.endpoint.access} · ${stamp(session.synced)}',
              style: TextStyle(color: scheme.onSurfaceVariant),
            ),
            if (!session.online)
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Text(
                  d.pending ? '请核对节点授权。若已同意绑定，点击重新连接。' : session.status,
                  style: const TextStyle(color: amber),
                ),
              ),
            if (session.admin != null)
              Padding(
                padding: const EdgeInsets.only(top: 12),
                child: FilledButton.icon(
                  onPressed: () => openAdmin(context, session),
                  icon: const Icon(Icons.settings_outlined),
                  label: Text(
                    session.pairing['status'] == 'confirm' ? '处理联系人申请' : '管理节点',
                  ),
                ),
              ),
            ExpansionTile(
              title: const Text('核对证书'),
              tilePadding: EdgeInsets.zero,
              children: [
                Fingerprint('节点指纹', d.endpoint.pin),
                Fingerprint('设备指纹', d.pin),
              ],
            ),
            Wrap(
              spacing: 12,
              children: [
                TextButton.icon(
                  onPressed: session.connecting ? null : session.refresh,
                  icon: const Icon(Icons.refresh),
                  label: Text(session.online ? '同步' : '重新连接'),
                ),
                TextButton(
                  onPressed: remove,
                  child: const Text('移除本机绑定', style: TextStyle(color: amber)),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
