import 'dart:async';

import 'package:flutter/material.dart';

import 'admin.dart';
import 'agents.dart';
import 'appearance.dart';
import 'binding_page.dart';
import 'brand.dart';
import 'cache.dart';
import 'development.dart';
import 'inbox.dart';
import 'link_inbox.dart';
import 'localization.dart';
import 'project_prompt.dart';
import 'identity.dart';
import 'session.dart';
import 'ui.dart';
import 'update_button.dart';
import 'workspace.dart';

class Home extends StatefulWidget {
  const Home({super.key, required this.appearance, required this.language});
  final AppearanceController appearance;
  final LanguageController language;
  @override
  State<Home> createState() => _HomeState();
}

class _HomeState extends State<Home> with WidgetsBindingObserver {
  final workspace = Workspace();
  int tab = 0;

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
    if (ok) notice(context, tr(context, '绑定成功', 'Node bound'));
  }

  Future<void> forget(NodeSession session) async {
    final confirm = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const LocalizedText('移除本机绑定？', english: 'Remove this binding?'),
        content: Text(
          tr(
            context,
            '将从手机删除 ${peerLabel(session.address)} 的设备凭据和本次会话记录。请同时在所属节点控制台撤销授权。',
            'This removes the device credential and local history for ${peerLabel(session.address)}. Revoke the binding in the Node console as well.',
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const LocalizedText('取消', english: 'Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const LocalizedText('移除绑定', english: 'Remove binding'),
          ),
        ],
      ),
    );
    if (confirm != true || !mounted) return;
    try {
      await workspace.forget(session);
    } catch (e) {
      if (mounted) {
        notice(
          context,
          tr(
            context,
            '无法清除凭据，请重试',
            'Could not remove the credential. Try again.',
          ),
        );
      }
    }
  }

  Future<void> toggleNodePin(NodeGroup group) async {
    try {
      await workspace.togglePinned(group.key);
    } catch (_) {
      if (mounted) {
        notice(
          context,
          tr(
            context,
            '无法保存节点排序，请重试',
            'Could not save the Node order. Try again.',
          ),
        );
      }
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
                title: LocalizedText('本地缓存', english: 'Local cache'),
                subtitle: LocalizedText(
                  '按消息最后变化时间保留，最多每个联系人或房间 100 条。只清理手机副本，保留节点历史、已读标记和绑定。',
                  english:
                      'Keep messages by their last change, up to 100 per contact or room. Only phone copies are cleared.',
                ),
              ),
              for (final days in retentionOptions)
                ListTile(
                  title: Text(
                    days == 0
                        ? tr(
                            context,
                            '不保存消息到手机',
                            'Do not save messages on this phone',
                          )
                        : tr(context, '保留 $days 天', 'Keep for $days days'),
                  ),
                  trailing: workspace.retention == days
                      ? const Icon(Icons.check, color: teal)
                      : null,
                  onTap: () => Navigator.pop(context, days),
                ),
              ListTile(
                leading: const Icon(Icons.delete_outline),
                title: const LocalizedText(
                  '立即清理本地缓存',
                  english: 'Clear local cache now',
                ),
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
      if (mounted) {
        notice(
          context,
          selection < 0
              ? tr(context, '已清理手机缓存', 'Phone cache cleared')
              : tr(context, '已更新缓存期限', 'Cache retention updated'),
        );
      }
    } catch (_) {
      if (mounted) {
        notice(
          context,
          tr(
            context,
            '无法更新本地缓存，请重试',
            'Could not update the local cache. Try again.',
          ),
        );
      }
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
              title: LocalizedText('外观', english: 'Appearance'),
              subtitle: LocalizedText(
                '默认跟随手机系统的浅色或深色设置。',
                english:
                    'Follow the phone system light or dark setting by default.',
              ),
            ),
            for (final option in AppAppearance.values)
              ListTile(
                leading: Icon(option.icon),
                title: Text(
                  tr(context, option.label, switch (option) {
                    AppAppearance.system => 'Follow system',
                    AppAppearance.light => 'Light',
                    AppAppearance.dark => 'Dark',
                  }),
                ),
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
      if (mounted) {
        notice(
          context,
          tr(
            context,
            '无法保存外观设置，请重试',
            'Could not save the appearance setting. Try again.',
          ),
        );
      }
    }
  }

  Future<void> languageSettings() async {
    final choice = await showModalBottomSheet<AppLanguage>(
      context: context,
      showDragHandle: true,
      builder: (context) => SafeArea(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const ListTile(
              title: LocalizedText('语言', english: 'Language'),
              subtitle: LocalizedText(
                '跟随系统，或手动选择界面语言。',
                english: 'Follow the system or choose a language manually.',
              ),
            ),
            for (final option in AppLanguage.values)
              ListTile(
                title: Text(option.label),
                trailing: widget.language.value == option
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
      await widget.language.set(choice);
    } catch (_) {
      if (mounted) {
        notice(
          context,
          tr(
            context,
            '无法保存语言设置，请重试',
            'Could not save the language setting. Try again.',
          ),
        );
      }
    }
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: workspace,
    builder: (context, _) {
      final sessions = workspace.sessions;
      final groups = workspace.groups;
      final empty = groups.isEmpty;
      final inbox = empty ? null : Inbox(sessions);
      final workCount = inbox?.pending ?? 0;
      return Scaffold(
        appBar: AppBar(
          title: Row(
            children: [
              const BrandMark(size: 30),
              const SizedBox(width: 10),
              Text(
                empty
                    ? 'Link App'
                    : tr(
                        context,
                        tab == 0 ? '工作台' : '节点',
                        tab == 0 ? 'Workbench' : 'Nodes',
                      ),
              ),
            ],
          ),
          actions: [
            UpdateButton(bound: sessions.any((s) => !s.device.pending)),
            if (!empty || workspace.warning != null)
              IconButton(
                onPressed: workspace.refresh,
                icon: const Icon(Icons.refresh),
                tooltip: tr(context, '刷新', 'Refresh'),
              ),
            if (!empty)
              IconButton(
                onPressed: bind,
                icon: const Icon(Icons.add_link_rounded),
                tooltip: tr(context, '绑定节点', 'Bind Node'),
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
                          label: const LocalizedText(
                            '绑定第一个节点',
                            english: 'Bind your first Node',
                          ),
                        ),
                        Center(
                          child: Text(
                            tr(
                              context,
                              '仅连接你信任的节点',
                              'Connect only to Nodes you trust',
                            ),
                            style: TextStyle(
                              color: Theme.of(
                                context,
                              ).colorScheme.onSurfaceVariant,
                            ),
                          ),
                        ),
                      ] else if (tab == 0)
                        ..._desk(groups, inbox)
                      else ...[
                        for (final group in groups)
                          _NodeCard(group, (s) => forget(s)),
                        Card(
                          child: ListTile(
                            leading: const Icon(
                              Icons.storage_rounded,
                              color: teal,
                            ),
                            title: const LocalizedText(
                              '本地缓存',
                              english: 'Local cache',
                            ),
                            subtitle: Text(
                              workspace.retention == 0
                                  ? tr(
                                      context,
                                      '不保存消息到手机',
                                      'Do not save messages on this phone',
                                    )
                                  : tr(
                                      context,
                                      '加密保存 ${workspace.retention} 天',
                                      'Encrypted for ${workspace.retention} days',
                                    ),
                            ),
                            trailing: const Icon(Icons.chevron_right),
                            onTap: cacheSettings,
                          ),
                        ),
                        Card(
                          child: ListTile(
                            leading: Icon(widget.appearance.value.icon),
                            title: const LocalizedText(
                              '外观',
                              english: 'Appearance',
                            ),
                            subtitle: Text(
                              tr(
                                context,
                                widget.appearance.value.label,
                                switch (widget.appearance.value) {
                                  AppAppearance.system => 'Follow system',
                                  AppAppearance.light => 'Light',
                                  AppAppearance.dark => 'Dark',
                                },
                              ),
                            ),
                            trailing: const Icon(Icons.chevron_right),
                            onTap: appearanceSettings,
                          ),
                        ),
                        Card(
                          child: ListTile(
                            leading: const Icon(Icons.language_rounded),
                            title: const LocalizedText(
                              '语言',
                              english: 'Language',
                            ),
                            subtitle: Text(widget.language.value.label),
                            trailing: const Icon(Icons.chevron_right),
                            onTap: languageSettings,
                          ),
                        ),
                        OutlinedButton.icon(
                          onPressed: bind,
                          icon: const Icon(Icons.add),
                          label: const LocalizedText(
                            '绑定其他节点',
                            english: 'Bind another Node',
                          ),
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
                    label: tr(context, '工作台', 'Workbench'),
                  ),
                  NavigationDestination(
                    icon: Icon(Icons.dns_outlined),
                    selectedIcon: Icon(Icons.dns),
                    label: tr(context, '节点', 'Nodes'),
                  ),
                ],
              ),
      );
    },
  );

  List<Widget> _desk(List<NodeGroup> groups, [Inbox? current]) {
    final scheme = Theme.of(context).colorScheme;
    final sessions = workspace.sessions;
    final inbox = current ?? Inbox(sessions);
    final orderedGroups = _orderedGroups(groups, inbox);
    final groupCards = <(NodeGroup, List<Widget>)>[];
    for (final group in orderedGroups) {
      final cards = agentCardsForGroup(group);
      if (cards.isNotEmpty) groupCards.add((group, cards));
    }
    // `agentCardsForGroup` may also return an informational ACP hint. Count
    // identities from the Node groups so that the summary never calls that
    // hint an Agent.
    final agentCount = groups.fold<int>(
      0,
      (total, group) => total + group.agentCount,
    );
    final needsAction = inbox.pending > 0 || inbox.newCount > 0;
    return [
      _DeskSummary(
        nodes: groups.length,
        online: groups.where((g) => g.online).length,
        agents: agentCount,
        attention: inbox.pending,
      ),
      if (needsAction) const Section('需要处理', english: 'Needs attention'),
      for (final (s, route) in inbox.collaborations)
        CollaborationCard(s, route),
      for (final (s, share) in inbox.requests) _ProjectRequestCard(s, share),
      for (final s in inbox.approvals)
        Card(
          child: ListTile(
            leading: const Icon(Icons.person_add_alt, color: teal),
            title: Text(
              tr(
                context,
                '${s.pairing["peer"]} 请求建立联系',
                '${s.pairing["peer"]} requested a connection',
              ),
            ),
            subtitle: Text(
              tr(context, '${s.label} · 查看申请', '${s.label} · Review request'),
            ),
            trailing: const Icon(Icons.chevron_right),
            onTap: () => openAdmin(context, s),
          ),
        ),
      // Keep one stable entry point even after all events have been read. The
      // inbox still provides the empty state and remains the place to find
      // newly arrived messages.
      LinkInboxCard(sessions, inbox),
      if (groupCards.isNotEmpty)
        for (final entry in groupCards)
          NodeSection(
            entry.$1,
            pinned: workspace.isPinned(entry.$1.key),
            onTogglePin: () => toggleNodePin(entry.$1),
            children: entry.$2,
          )
      else if (groups.any((g) => g.online))
        ListTile(
          title: const LocalizedText('查看会话', english: 'Open sessions'),
          trailing: const Icon(Icons.chevron_right_rounded),
          onTap: () => setState(() => tab = 1),
        ),
      if (groups.any((g) => !g.online))
        StatusBanner(
          tr(
            context,
            '有节点离线，当前显示最近同步内容。',
            'A Node is offline. Showing the latest synchronized content.',
          ),
          icon: Icons.cloud_off_outlined,
        ),
      if (inbox.pending == 0 && inbox.newCount == 0)
        Row(
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            Icon(
              Icons.done_all_rounded,
              size: 18,
              color: scheme.onSurfaceVariant,
            ),
            SizedBox(width: 6),
            Text(
              tr(context, '已全部处理', 'All caught up'),
              style: TextStyle(color: scheme.onSurfaceVariant),
            ),
          ],
        ),
    ];
  }

  List<NodeGroup> _orderedGroups(List<NodeGroup> groups, Inbox inbox) {
    final result = [...groups];
    result.sort((a, b) {
      final aPin = workspace.pinnedIndex(a.key);
      final bPin = workspace.pinnedIndex(b.key);
      if (aPin != bPin) return aPin.compareTo(bPin);
      final aPriority = _groupPriority(a, inbox);
      final bPriority = _groupPriority(b, inbox);
      if (aPriority != bPriority) return bPriority.compareTo(aPriority);
      final aActivity = _groupActivity(a, inbox);
      final bActivity = _groupActivity(b, inbox);
      if (aActivity != bActivity) return bActivity.compareTo(aActivity);
      final label = a.label.toLowerCase().compareTo(b.label.toLowerCase());
      return label != 0 ? label : a.key.compareTo(b.key);
    });
    return result;
  }

  bool _belongs(NodeGroup group, NodeSession session) =>
      group.sessions.contains(session);

  int _groupPriority(NodeGroup group, Inbox inbox) {
    if (inbox.approvals.any(group.sessions.contains) ||
        inbox.requests.any((item) => _belongs(group, item.$1)) ||
        inbox.collaborations.any((item) => _belongs(group, item.$1)) ||
        inbox.attention.any((item) => _belongs(group, item.$1))) {
      return 4;
    }
    if (inbox.unread.any((item) => _belongs(group, item.$1))) return 3;
    if (group.sessions.any(
      (session) => session.projects.any(
        (project) =>
            project['state'] == 'running' || project['state'] == 'waiting',
      ),
    )) {
      return 2;
    }
    if (inbox.recent.any((item) => _belongs(group, item.$1))) return 1;
    return 0;
  }

  int _groupActivity(NodeGroup group, Inbox inbox) {
    var latest = 0;
    for (final item in [...inbox.recent, ...inbox.unread, ...inbox.attention]) {
      if (_belongs(group, item.$1)) {
        final created = item.$3['createdAt'];
        if (created is int && created > latest) latest = created;
      }
    }
    for (final session in group.sessions) {
      final synced = session.synced?.millisecondsSinceEpoch ?? 0;
      if (synced ~/ 1000 > latest) latest = synced ~/ 1000;
      for (final project in session.projects) {
        final updated = project['updatedAt'];
        if (updated is int && updated > latest) latest = updated;
      }
    }
    return latest;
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
                '${ready ? tr(context, "在线", "Online") : tr(context, "离线", "Offline")} · $online/$nodes ${tr(context, "节点", "Nodes")} · $agents Agent',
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
                '$attention ${tr(context, "待处理", "pending")}',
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
        notice(
          context,
          tr(
            context,
            '请求已经处理或连接已断开',
            'The request was handled or the connection closed',
          ),
        );
      } else {
        await showProjectPrompt(context, widget.node, widget.share, prompt);
      }
    } catch (_) {
      if (mounted) {
        notice(
          context,
          tr(
            context,
            '无法读取请求，请稍后重试',
            'Could not read the request. Try again later',
          ),
        );
      }
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  @override
  Widget build(BuildContext context) => Card(
    child: ListTile(
      leading: const Icon(Icons.front_hand_outlined, color: amber),
      title: Text(
        tr(
          context,
          '${agentName(widget.share["provider"])} 等你确认',
          '${agentName(widget.share["provider"])} is waiting for your review',
        ),
      ),
      subtitle: Text('${widget.node.label} · ${widget.share["title"]}'),
      trailing: FilledButton.tonal(
        onPressed: loading ? null : open,
        child: Text(
          tr(context, loading ? '读取中' : '处理', loading ? 'Loading' : 'Review'),
        ),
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
              tr(context, '连接你的节点', 'Connect your Node'),
              style: Theme.of(
                context,
              ).textTheme.headlineMedium?.copyWith(fontWeight: FontWeight.bold),
            ),
            const SizedBox(height: 12),
            Text(
              tr(
                context,
                '尚未配置 Hub。扫码后从你的 Node 获取连接地址，以后打开 App 自动重连。',
                'No Hub is configured. Scan the QR code to get the connection from your Node. Link will reconnect when you open it again.',
              ),
              style: TextStyle(
                color: scheme.onSurfaceVariant,
                height: 1.6,
                fontSize: 16,
              ),
            ),
            const SizedBox(height: 20),
            const Divider(),
            for (final (icon, title, english) in const [
              (
                Icons.desktop_windows_outlined,
                '打开本机网页「绑定 App」，或运行 link_node bind-app',
                'Open the local “Bind App” page or run link_node bind-app',
              ),
              (
                Icons.qr_code_scanner,
                '用手机扫描网页或终端二维码',
                'Scan the QR code on the page or in the terminal',
              ),
              (
                Icons.fingerprint,
                '核对双方指纹，在电脑上确认',
                'Compare both fingerprints and confirm on the computer',
              ),
            ])
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 12),
                child: Row(
                  children: [
                    Icon(icon, color: scheme.primary),
                    const SizedBox(width: 14),
                    Expanded(child: Text(tr(context, title, english))),
                  ],
                ),
              ),
          ],
        ),
      ),
    );
  }
}

class _NodeCard extends StatelessWidget {
  const _NodeCard(this.group, this.remove);
  final NodeGroup group;
  final void Function(NodeSession) remove;
  @override
  Widget build(BuildContext context) {
    final primary = group.primary;
    final statusSession =
        group.sessions.where((session) => session.online).firstOrNull ??
        primary;
    final manager = group.sessions
        .where((session) => session.admin != null)
        .firstOrNull;
    final d = primary.device;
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
                  color: group.online ? teal : scheme.onSurfaceVariant,
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Text(
                    group.label,
                    style: const TextStyle(
                      fontWeight: FontWeight.bold,
                      fontSize: 17,
                    ),
                  ),
                ),
                BadgeText(
                  statusSession.device.pending
                      ? tr(context, '待核对', 'Needs review')
                      : group.online
                      ? pathLabel(context, statusSession.connectionPath)
                      : tr(context, '离线', 'Offline'),
                  color: group.online ? teal : amber,
                ),
              ],
            ),
            const SizedBox(height: 10),
            Text(
              d.endpoint.hub,
              style: TextStyle(color: scheme.onSurfaceVariant),
            ),
            Text(
              [
                '${tr(context, 'Node', 'Node')} ${group.nodeVersion ?? tr(context, '版本未知', 'version unknown')}',
                manager == null
                    ? tr(context, '个人设备', 'Personal device')
                    : tr(context, '完整 Node 管理', 'Full Node management'),
                '${group.sessions.length} ${tr(context, '个本机绑定', 'local binding(s)')}',
                stamp(statusSession.synced),
              ].join(' · '),
              style: TextStyle(color: scheme.onSurfaceVariant),
            ),
            if (group.bindingLabels.length > 1)
              Text(
                '${tr(context, '访问凭据', 'Access bindings')} · ${group.bindingLabels.join(' · ')}',
                style: TextStyle(color: scheme.onSurfaceVariant),
              ),
            if (!group.online)
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Text(
                  d.pending
                      ? tr(
                          context,
                          '请核对节点授权。若已同意绑定，点击重新连接。',
                          'Review Node authorization. If you approved the binding, reconnect.',
                        )
                      : localizedStatus(context, statusSession.status),
                  style: const TextStyle(color: amber),
                ),
              ),
            if (manager != null)
              Padding(
                padding: const EdgeInsets.only(top: 12),
                child: FilledButton.icon(
                  onPressed: () => openAdmin(context, manager),
                  icon: const Icon(Icons.settings_outlined),
                  label: Text(
                    tr(
                      context,
                      manager.pairing['status'] == 'confirm'
                          ? '处理联系人申请'
                          : '管理节点',
                      manager.pairing['status'] == 'confirm'
                          ? 'Review contact request'
                          : 'Manage Node',
                    ),
                  ),
                ),
              ),
            if (group.hasLegacyIdentityBinding)
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Text(
                  tr(
                    context,
                    '同一个 Node 的旧身份绑定已归并显示，Agent 在节点内切换。',
                    'Legacy bindings for this Node are grouped here. Switch Agents inside the Node.',
                  ),
                  style: TextStyle(
                    color: scheme.onSurfaceVariant,
                    fontSize: 12,
                  ),
                ),
              ),
            ExpansionTile(
              title: Text(
                tr(
                  context,
                  group.sessions.length > 1 ? '访问凭据与证书' : '核对证书',
                  group.sessions.length > 1
                      ? 'Access bindings and certificate'
                      : 'Verify certificate',
                ),
              ),
              tilePadding: EdgeInsets.zero,
              children: [
                Fingerprint(
                  tr(context, '节点指纹', 'Node fingerprint'),
                  d.endpoint.pin,
                ),
                for (final session in group.sessions) ...[
                  if (group.sessions.length > 1)
                    ListTile(
                      contentPadding: EdgeInsets.zero,
                      title: Text(
                        session.device.endpoint.admin
                            ? tr(
                                context,
                                '完整 Node 管理绑定',
                                'Full Node management binding',
                              )
                            : tr(
                                context,
                                '旧身份绑定 · ${peerLabel(session.address)}',
                                'Legacy identity binding · ${peerLabel(session.address)}',
                              ),
                      ),
                      subtitle: Text(
                        '${peerLabel(session.address)} · '
                        '${session.online ? tr(context, '在线', 'Online') : tr(context, '离线', 'Offline')}',
                      ),
                      trailing: TextButton(
                        onPressed: () => remove(session),
                        child: const LocalizedText(
                          '移除',
                          english: 'Remove',
                          style: TextStyle(color: amber),
                        ),
                      ),
                    ),
                  Fingerprint(
                    group.sessions.length > 1
                        ? tr(
                            context,
                            '设备指纹 · ${peerLabel(session.address)}',
                            'Device fingerprint · ${peerLabel(session.address)}',
                          )
                        : tr(context, '设备指纹', 'Device fingerprint'),
                    session.device.pin,
                  ),
                ],
              ],
            ),
            Wrap(
              spacing: 12,
              children: [
                TextButton.icon(
                  onPressed: group.connecting ? null : primary.refresh,
                  icon: const Icon(Icons.refresh),
                  label: Text(
                    tr(
                      context,
                      group.online ? '同步' : '重新连接',
                      group.online ? 'Sync' : 'Reconnect',
                    ),
                  ),
                ),
                if (group.sessions.length == 1)
                  TextButton(
                    onPressed: () => remove(primary),
                    child: const LocalizedText(
                      '移除本机绑定',
                      english: 'Remove local binding',
                      style: TextStyle(color: amber),
                    ),
                  ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
