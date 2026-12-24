import 'dart:async';

import 'package:flutter/material.dart';

import 'admin.dart';
import 'binding_page.dart';
import 'cache.dart';
import 'inbox.dart';
import 'conversation.dart';
import 'identity.dart';
import 'session.dart';
import 'ui.dart';
import 'update_button.dart';
import 'workspace.dart';

class Home extends StatefulWidget {
  const Home({super.key});
  @override
  State<Home> createState() => _HomeState();
}

class _HomeState extends State<Home> with WidgetsBindingObserver {
  final workspace = Workspace();
  int tab = 0;
  static const titles = ['工作台', '会话', '节点'];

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
    setState(() => tab = ok ? 1 : 2);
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

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: workspace,
    builder: (context, _) {
      final sessions = workspace.sessions;
      final empty = sessions.isEmpty;
      return Scaffold(
        appBar: AppBar(
          title: Row(
            children: [
              const Icon(Icons.hub_rounded, color: teal, size: 27),
              const SizedBox(width: 10),
              Text(empty ? 'Link' : titles[tab]),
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
                        Text(warning, style: const TextStyle(color: amber)),
                      if (empty) ...[
                        const SizedBox(height: 28),
                        const _Welcome(),
                        const SizedBox(height: 8),
                        FilledButton.icon(
                          onPressed: bind,
                          icon: const Icon(Icons.add_link),
                          label: const Text('绑定第一个节点'),
                        ),
                        const Center(
                          child: Text(
                            '仅连接你信任的节点',
                            style: TextStyle(color: muted),
                          ),
                        ),
                      ] else if (tab == 0)
                        ..._desk(sessions)
                      else if (tab == 1)
                        ..._chats(sessions)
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
                destinations: const [
                  NavigationDestination(
                    icon: Icon(Icons.dashboard_outlined),
                    selectedIcon: Icon(Icons.dashboard),
                    label: '工作台',
                  ),
                  NavigationDestination(
                    icon: Icon(Icons.forum_outlined),
                    selectedIcon: Icon(Icons.forum),
                    label: '会话',
                  ),
                  NavigationDestination(
                    icon: Icon(Icons.dns_outlined),
                    selectedIcon: Icon(Icons.dns),
                    label: '节点',
                  ),
                ],
              ),
      );
    },
  );

  List<Widget> _desk(List<NodeSession> sessions) {
    final inbox = Inbox(sessions);
    List<Widget> tiles(List<Activity> items) => [
      for (final (s, p, e) in items.take(10)) _Activity(s, p, e),
    ];

    final online = sessions.where((s) => s.online).length;
    return [
      _Summary(
        online: online,
        total: sessions.length,
        attention: inbox.pending,
        onTap: () => setState(() => tab = 2),
      ),
      if (online < sessions.length)
        const Text('离线身份仅显示上次同步内容，连接状态见「节点」。', style: TextStyle(color: amber)),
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
      if (inbox.attention.isNotEmpty) ...[
        const Section('需要核对'),
        ...tiles(inbox.attention),
      ],
      if (inbox.unread.isNotEmpty) ...[
        const Section('未读动态'),
        ...tiles(inbox.unread),
      ],
      if (inbox.pending == 0 && inbox.unread.isEmpty)
        const Hint(Icons.done_all, '已全部处理', '历史消息和任务可在「会话」中查看。'),
    ];
  }

  List<Widget> _chats(List<NodeSession> sessions) => [
    for (final s in sessions) ...[
      Section(s.address),
      if (s.admin != null) IdentitySwitch(s),
      Row(
        children: [
          BadgeText(
            s.online ? (s.writable ? '可收发' : '只读') : '离线',
            color: s.online ? teal : muted,
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Text(
              s.online
                  ? '${s.connectionPath} · 最近同步 ${stamp(s.synced)}'
                  : s.status,
              style: const TextStyle(color: muted),
            ),
          ),
        ],
      ),
      if (s.admin != null)
        OutlinedButton.icon(
          onPressed: () => openAdmin(context, s),
          icon: const Icon(Icons.tune),
          label: const Text('管理联系人'),
        ),
      if (s.conversations.isEmpty && s.admin == null)
        Text(
          s.online ? '暂无联系人或房间，请在节点上添加。' : '请在节点页检查设备连接。',
          style: const TextStyle(color: muted),
        ),
      for (final peer in s.conversations) _Contact(s, peer),
    ],
  ];
}

class _Welcome extends StatelessWidget {
  const _Welcome();
  @override
  Widget build(BuildContext context) => Card(
    child: Padding(
      padding: const EdgeInsets.all(24),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const CircleAvatar(
            backgroundColor: pale,
            radius: 32,
            child: Icon(Icons.devices_rounded, size: 34, color: teal),
          ),
          const SizedBox(height: 24),
          Text(
            '连接你的节点',
            style: Theme.of(
              context,
            ).textTheme.headlineMedium?.copyWith(fontWeight: FontWeight.bold),
          ),
          const SizedBox(height: 12),
          const Text(
            '尚未配置 Hub。扫码后从你的 Node 获取连接地址，以后打开 App 自动重连。',
            style: TextStyle(color: muted, height: 1.6, fontSize: 16),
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
                  Icon(icon, color: teal),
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

class _Summary extends StatelessWidget {
  const _Summary({
    required this.online,
    required this.total,
    required this.attention,
    required this.onTap,
  });
  final int online, total, attention;
  final VoidCallback onTap;
  @override
  Widget build(BuildContext context) => Material(
    borderRadius: BorderRadius.circular(22),
    clipBehavior: Clip.antiAlias,
    color: ink,
    child: InkWell(
      onTap: onTap,
      child: Padding(
        padding: const EdgeInsets.all(22),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                const Icon(
                  Icons.hub_outlined,
                  color: Color(0xff7ce2c6),
                  size: 20,
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: Text(
                    '$online / $total 个身份在线',
                    style: const TextStyle(color: Colors.white),
                  ),
                ),
                const Icon(
                  Icons.arrow_forward_ios,
                  color: Colors.white70,
                  size: 15,
                ),
              ],
            ),
            const SizedBox(height: 22),
            Text(
              '$attention 项需要核对',
              style: const TextStyle(
                fontSize: 26,
                fontWeight: FontWeight.w700,
                color: Colors.white,
              ),
            ),
            const SizedBox(height: 6),
            const Text(
              '待确认的申请、未读追问与异常',
              style: TextStyle(color: Colors.white70, fontSize: 13),
            ),
          ],
        ),
      ),
    ),
  );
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
              const SizedBox(height: 4),
              Text(
                '${session.address} · ${eventTime(event)}',
                style: const TextStyle(color: muted, fontSize: 12),
              ),
            ],
          ),
        ),
        trailing: const Icon(Icons.chevron_right),
        onTap: () {
          session.markRead(peer, [event]);
          openConversation(context, session, peer, focus: event);
        },
      ),
    );
  }
}

class _Contact extends StatelessWidget {
  const _Contact(this.session, this.peer);
  final NodeSession session;
  final String peer;
  @override
  Widget build(BuildContext context) {
    final last = session.history[peer]?.events.lastOrNull;
    final room = peer.startsWith('#');
    final path = session.peers
        .where((p) => p['address'] == peer)
        .firstOrNull?['path'];
    return Card(
      child: ListTile(
        contentPadding: const EdgeInsets.symmetric(vertical: 5, horizontal: 14),
        leading: CircleAvatar(
          backgroundColor: pale,
          foregroundColor: teal,
          child: room
              ? const Icon(Icons.tag)
              : Text(peer.split('/').last[0].toUpperCase()),
        ),
        title: Text(
          peer,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          style: const TextStyle(fontWeight: FontWeight.w600),
        ),
        subtitle: Text(
          last?['text'] ?? '暂无消息',
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
        ),
        trailing: Column(
          mainAxisAlignment: MainAxisAlignment.center,
          crossAxisAlignment: CrossAxisAlignment.end,
          children: [
            if (last != null)
              Text(
                eventTime(last),
                style: const TextStyle(fontSize: 12, color: muted),
              ),
            Text(
              !session.online
                  ? '离线'
                  : room
                  ? '房间'
                  : paths[path] ?? '',
              style: const TextStyle(fontSize: 12, color: teal),
            ),
          ],
        ),
        onTap: () => openConversation(context, session, peer),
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
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(Icons.dns_rounded, color: session.online ? teal : muted),
                const SizedBox(width: 12),
                Expanded(
                  child: Text(
                    session.address,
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
            Text(d.endpoint.hub, style: const TextStyle(color: muted)),
            Text(
              '${d.endpoint.access} · ${stamp(session.synced)}',
              style: const TextStyle(color: muted),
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
