import 'dart:async';

import 'package:flutter/material.dart';

import 'admin.dart';
import 'agents.dart';
import 'alerts.dart';
import 'conversation.dart';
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
  late final workspace = Workspace(onAlert: _alert);
  bool alerts = false;
  bool english = false;
  int tab = 0;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    unawaited(workspace.load().then((_) => _resume()));
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    english = AppStrings.of(context).english;
  }

  void _alert(String device, Json hint) {
    if (alerts &&
        WidgetsBinding.instance.lifecycleState != AppLifecycleState.resumed) {
      unawaited(WorkAlerts.post(device, hint, english));
    }
  }

  Future<void> _resume() async {
    if (!mounted || workspace.loading || workspace.sessions.isEmpty) return;
    final enabled = await WorkAlerts.enable(english);
    if (!mounted) return;
    if (enabled != alerts) setState(() => alerts = enabled);
    final target = await WorkAlerts.take();
    if (target == null || !mounted) return;
    final node = workspace.sessions
        .where((s) => s.device.id == target['device'])
        .firstOrNull;
    if (node == null) return;
    await node.refresh();
    if (!mounted || !node.canSend || !workspace.sessions.contains(node)) return;
    final share = node.projects
        .where((s) => s['id'] == target['share'])
        .firstOrNull;
    if (share != null) {
      await Navigator.of(
        context,
      ).push(MaterialPageRoute(builder: (_) => DevelopmentPage(node, share)));
    } else if (node.personal &&
        target['agent'] == node.actor &&
        (target['caseId'] != null || target['eventId'] != null) &&
        node.conversations.contains(target['peer'])) {
      final peer = target['peer'] as String;
      final event = node.history[peer]?.events
          .where(
            (e) =>
                e['sender'] == peer &&
                (target['eventId'] != null
                    ? e['eventId'] == target['eventId']
                    : e['caseId'] == target['caseId']),
          )
          .lastOrNull;
      if (event != null) {
        openConversation(context, node, peer, focus: event);
      } else {
        // An older alert may have fallen outside the local history window.
        await Navigator.of(
          context,
        ).push(MaterialPageRoute(builder: (_) => LinkInboxPage([node])));
      }
    } else {
      setState(() => tab = 0);
      Navigator.of(context).popUntil((route) => route.isFirst);
    }
  }

  Future<void> setAlerts(bool on) async {
    final active = await WorkAlerts.enable(english, on: on);
    if (!mounted) return;
    setState(() => alerts = active);
    if (on && !active) {
      notice(
        context,
        tr(
          context,
          '请在系统设置中允许 Link App 发送通知',
          'Allow Link App notifications in system settings.',
        ),
      );
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed && !workspace.loading) {
      unawaited(workspace.refresh());
      unawaited(_resume());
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
      if (workspace.sessions.isEmpty && alerts) await setAlerts(false);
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
              Flexible(
                child: FittedBox(
                  fit: BoxFit.scaleDown,
                  child: Text(
                    empty
                        ? 'Link App'
                        : tr(
                            context,
                            tab == 0 ? '工作台' : '节点',
                            tab == 0 ? 'Workbench' : 'Nodes',
                          ),
                  ),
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
                        ..._desk(groups, inbox!)
                      else ...[
                        for (final group in groups)
                          _NodeCard(group, (s) => forget(s)),
                        Card(
                          child: SwitchListTile(
                            secondary: const Icon(
                              Icons.notifications_outlined,
                              color: teal,
                            ),
                            title: const LocalizedText(
                              '后台工作通知',
                              english: 'Background alerts',
                            ),
                            subtitle: const LocalizedText(
                              '保持消息连接，锁屏时提醒确认和结果。关闭应用后停止。',
                              english:
                                  'Stay connected for approvals and results until the app closes.',
                            ),
                            value: alerts,
                            onChanged: setAlerts,
                          ),
                        ),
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

  List<Widget> _desk(List<NodeGroup> groups, Inbox inbox) {
    final groupCards = [
      for (final group in _orderedGroups(groups, inbox))
        if (group.agentCount > 0) (group, agentCardsForGroup(group)),
    ];
    final online = groups.where((g) => g.online).length;
    final total = groups.length;
    final agents = groups.fold<int>(0, (sum, g) => sum + g.agentCount);
    final overview = tr(
      context,
      '$online/$total 节点在线 · $agents Agent',
      '$online/$total online · $agents Agents',
    );
    return [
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
      LinkInboxCard(workspace.sessions, inbox, overview),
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
          title: const LocalizedText('管理节点', english: 'Manage Nodes'),
          trailing: const Icon(Icons.chevron_right_rounded),
          onTap: () => setState(() => tab = 1),
        ),
      if (groups.any(
        (g) => !g.online && !g.connecting && !g.statusSession.reconnecting,
      ))
        StatusBanner(
          tr(
            context,
            '有节点离线，当前显示最近同步内容。',
            'A Node is offline. Showing the latest synchronized content.',
          ),
          icon: Icons.cloud_off_outlined,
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
    if (!group.online) return -1;
    if (inbox.approvals.any(group.sessions.contains) ||
        inbox.requests.any((item) => _belongs(group, item.$1)) ||
        inbox.attention.any((item) => _belongs(group, item.$1))) {
      return 3;
    }
    var priority = 0;
    for (final session in group.sessions) {
      for (final agent in session.visibleIdentities) {
        final rank = agentPriority(session, agent);
        if (rank == 2) return 3;
        if (rank == 1) priority = 2;
      }
    }
    if (priority != 0) return priority;
    if (inbox.unread.any((item) => _belongs(group, item.$1))) return 1;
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
      for (final project in session.projects) {
        final updated = project['updatedAt'];
        if (updated is int && updated > latest) latest = updated;
      }
    }
    return latest;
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
                '在电脑上打开 Link Node，用手机扫码。绑定一次，以后自动连接。',
                'Open Link Node on your computer and scan its QR code. After pairing, Link reconnects automatically.',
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
                '在电脑的 Node 网页选择「绑定 App」',
                'On your computer, open Bind App in the Node console',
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
            const SetupHelp(),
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
    final statusSession = group.statusSession;
    final manager = group.sessions.where((s) => s.admin != null).firstOrNull;
    final d = primary.device;
    final scheme = Theme.of(context).colorScheme;
    return Card(
      child: Padding(
        padding: const EdgeInsets.fromLTRB(16, 14, 16, 4),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(
                  Icons.dns_rounded,
                  color: group.online
                      ? scheme.primary
                      : scheme.onSurfaceVariant,
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Text(
                    group.label,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(
                      fontWeight: FontWeight.bold,
                      fontSize: 17,
                    ),
                  ),
                ),
                BadgeText(
                  statusSession.device.pending
                      ? tr(context, '待核对', 'Needs review')
                      : nodeConnectionLabel(context, statusSession),
                  color: group.online && !statusSession.syncDelayed
                      ? teal
                      : amber,
                ),
              ],
            ),
            Text(
              'Node ${group.nodeVersion ?? tr(context, '版本未知', 'version unknown')} · ${group.agentCount} Agent',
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
                  style: TextStyle(color: scheme.onSurfaceVariant),
                ),
              ),
            Wrap(
              spacing: 8,
              children: [
                if (manager != null)
                  TextButton.icon(
                    onPressed: () => openAdmin(context, manager),
                    icon: const Icon(Icons.settings_outlined),
                    label: Text(
                      manager.pairing['status'] == 'confirm'
                          ? tr(context, '处理联系人申请', 'Review contact request')
                          : tr(context, '管理节点', 'Manage Node'),
                    ),
                  ),
                if (!group.online || statusSession.syncDelayed)
                  IconButton(
                    onPressed: statusSession.connecting
                        ? null
                        : statusSession.refresh,
                    icon: const Icon(Icons.refresh),
                    tooltip: statusSession.syncDelayed
                        ? tr(context, '重新同步', 'Sync again')
                        : tr(context, '重新连接', 'Reconnect'),
                  ),
              ],
            ),
            ExpansionTile(
              title: Text(tr(context, '节点详情与证书', 'Details and certificates')),
              tilePadding: EdgeInsets.zero,
              dense: true,
              expandedCrossAxisAlignment: CrossAxisAlignment.start,
              children: [
                SelectableText(d.endpoint.hub),
                Text(
                  [
                    tr(
                      context,
                      '${group.sessions.length} 个本机绑定',
                      '${group.sessions.length} local binding(s)',
                    ),
                    stamp(statusSession.synced),
                  ].join(' · '),
                ),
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
