import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'development.dart';
import 'identity.dart';
import 'session.dart';
import 'ui.dart';
import 'wire.dart';

String _storageBytes(Object? value) {
  if (value is! num) return '—';
  const units = ['B', 'KB', 'MB', 'GB'];
  var amount = value.toDouble();
  var index = 0;
  while (amount >= 1024 && index < units.length - 1) {
    amount /= 1024;
    index++;
  }
  return '${amount.toStringAsFixed(index == 0 ? 0 : 1)} ${units[index]}';
}

void openAdmin(BuildContext context, NodeSession node) {
  Navigator.of(
    context,
  ).push(MaterialPageRoute(builder: (_) => AdminPage(node)));
}

Future<bool> _confirm(BuildContext context, String title, String text) async =>
    await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(title),
        content: Text(text),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: const Text('返回'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('确定'),
          ),
        ],
      ),
    ) ??
    false;

class IdentitySwitch extends StatelessWidget {
  const IdentitySwitch({
    required this.identities,
    required this.value,
    required this.onChanged,
    super.key,
  });
  final List<Json> identities;
  final String? value;
  final ValueChanged<String> onChanged;

  @override
  Widget build(BuildContext context) => DropdownButtonFormField<String>(
    key: ValueKey(value),
    decoration: InputDecoration(
      labelText: '选择 Agent',
    ),
    isExpanded: true,
    initialValue: value,
    items: [
      for (final identity in identities)
        DropdownMenuItem(
          value: identity['name'],
          child: Text(
            agentName(identity['name']),
            overflow: TextOverflow.ellipsis,
          ),
        ),
    ],
    onChanged: (value) {
      if (value != null) onChanged(value);
    },
  );
}

class AdminPage extends StatefulWidget {
  const AdminPage(this.node, {super.key});
  final NodeSession node;
  @override
  State<AdminPage> createState() => _AdminPageState();
}

class _AdminPageState extends State<AdminPage> {
  NodeSession get node => widget.node;
  bool busy = false;
  bool get ready => !busy && node.online;
  String? selectedAgent;

  List<Json> get agents => node.visibleIdentities
      .where((identity) => identity['human'] != true)
      .toList(growable: false);

  String? get activeAgent => agents.any((identity) => identity['name'] == selectedAgent)
      ? selectedAgent
      : agents.firstOrNull?['name'] as String?;

  Future<void> perform(String operation, Json data) async {
    if (!ready) return;
    setState(() => busy = true);
    try {
      final result = await node.manage(operation, data);
      if (!mounted) return;
      if (operation == 'invite-node') {
        await showDialog<void>(
          context: context,
          builder: (context) => AlertDialog(
            title: const Text('邀请新节点入网'),
            content: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                const Text('将链接粘贴到新节点的「加入 Hub」。仅限一个节点，5 分钟内有效。'),
                const SizedBox(height: 16),
                SelectableText(result['link']),
              ],
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.pop(context),
                child: const Text('关闭'),
              ),
            ],
          ),
        );
      } else if (operation != 'decision') {
        notice(context, operation == 'request' ? '已提交申请，请查看配对状态' : '节点已更新');
      }
    } catch (e) {
      if (mounted) notice(context, e);
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> edit(String operation, {Json? contact}) async {
    final actor = activeAgent;
    if (actor == null) {
      notice(context, '请先添加 Agent');
      return;
    }
    final address = '${node.label}/$actor';
    final fields = switch (operation) {
      'request' => ('添加联系人', '识别号或地址', '3821-9654 或 alpha/project-a'),
      'identity' => ('添加 Agent', 'Agent 名称', '以小写字母开头，可包含数字和连字符'),
      _ => ('联系人', '', ''),
    };
    String value = '';
    bool? autoReply = contact?['autoReply'];
    String note = '';
    final result = await showDialog<String>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(fields.$1),
        content: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                contact == null
                    ? peerLabel(address)
                    : '${peerLabel(contact["address"])} → ${peerLabel(address)}',
              ),
              if (autoReply != null)
                StatefulBuilder(
                  builder: (context, rebuild) => SwitchListTile(
                    contentPadding: EdgeInsets.zero,
                    title: const Text('私信自动回复'),
                    subtitle: const Text('新私信会唤醒本机 Agent，使用本机模型额度。'),
                    value: autoReply!,
                    onChanged: (v) => rebuild(() => autoReply = v),
                  ),
                ),
              const SizedBox(height: 18),
              if (contact == null)
                TextFormField(
                  initialValue: value,
                  decoration: InputDecoration(
                    labelText: fields.$2,
                    hintText: fields.$3,
                  ),
                  onChanged: (text) => value = text.trim(),
                  autocorrect: false,
                ),
              const SizedBox(height: 12),
              if (operation == 'request') ...[
                TextField(
                  maxLength: 100,
                  onChanged: (text) => note = text.trim(),
                  decoration: const InputDecoration(labelText: '验证消息（选填）'),
                ),
                const Text('只填识别号时由对方选择接收身份。申请和验证消息经过 Hub。'),
              ] else if (contact == null)
                const Text('节点会在本机建立接入配置。新 Agent 会自动连接本机管理员，其他联系人需单独添加。'),
            ],
          ),
        ),
        actions: [
          if (contact != null)
            TextButton(
              onPressed: () => Navigator.pop(context, 'remove'),
              child: const Text('移除联系人', style: TextStyle(color: amber)),
            ),
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: const Text('取消'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, 'save'),
            child: Text(operation == 'request' ? '发送申请' : '保存'),
          ),
        ],
      ),
    );
    if (!mounted || result == null) return;
    if (operation == 'contact') {
      final remove = result == 'remove';
      if (remove &&
          !await _confirm(
            context,
            '移除联系人？',
            '将从 ${peerLabel(address)} 移除 ${peerLabel(contact!["address"])}，保留历史记录。',
          )) {
        return;
      }
      if (mounted) {
        await perform(operation, {
          'name': actor,
          'address': contact!['address'],
          'allowed': remove ? null : contact['allowedIncomingTasks'],
          if (!remove && autoReply != contact['autoReply'])
            'autoReply': autoReply,
        });
      }
    } else if (operation == 'identity') {
      if (!Wire.name.hasMatch(value)) return notice(context, '请核对 Agent 名称');
      await perform(operation, {'name': value, 'human': false});
    } else {
      if (value.isEmpty) return notice(context, '请输入识别号或地址');
      await perform(operation, {'name': actor, 'target': value, 'note': note});
    }
  }

  Future<void> decide(Json p, String action) async {
    String? name;
    if (action == 'approve' && p['selectable'] == true) {
      name = await showDialog<String>(
        context: context,
        builder: (context) => SimpleDialog(
          title: const Text('选择接收申请的身份'),
          children: [
            for (final i in agents)
              SimpleDialogOption(
                onPressed: () => Navigator.pop(context, i['name']),
                child: Text(i['self']),
              ),
          ],
        ),
      );
      if (!mounted || name == null) return;
    }
    await perform('decision', {'id': p['id'], 'action': action, 'name': ?name});
  }

  List<Widget> replies() {
    final mutedColor = Theme.of(context).colorScheme.onSurfaceVariant;
    final identity = agents.where((i) => i['name'] == activeAgent).firstOrNull;
    final contact = (identity?['peers'] as List?)
        ?.cast<Json>()
        .where((p) => p['address'] == node.device.endpoint.address)
        .firstOrNull;
    final enabled = contact?['autoReply'];
    if (identity == null) return [];
    if (contact == null || enabled is! bool) {
      return [
        const Section('自动回复'),
        Card(
          child: ListTile(
            title: const Text('手机消息自动回复'),
            subtitle: Text('${agentName(identity['name'])} 尚未建立手机联系人关系'),
          ),
        ),
      ];
    }
    return [
      const Section('自动回复'),
      Card(
        child: SwitchListTile(
          title: const Text('手机消息自动回复'),
          subtitle: Text(
            enabled
                ? '发给 ${agentName(identity['name'])} 的消息会自动回复'
                : '发给 ${agentName(identity['name'])} 的消息只进入收件箱',
          ),
          value: enabled,
          onChanged: !ready
              ? null
              : (value) => perform('contact', {
                  'name': identity['name'],
                  'address': contact['address'],
                  'allowed': contact['allowedIncomingTasks'],
                  'autoReply': value,
                }),
        ),
      ),
      Text(
        '回复会使用电脑上的模型额度。',
        style: TextStyle(color: mutedColor, fontSize: 13),
      ),
    ];
  }

  Widget agentScope() => Card(
    child: Padding(
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 8),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Text('当前 Agent', style: TextStyle(fontWeight: FontWeight.bold)),
          const SizedBox(height: 8),
          IdentitySwitch(
            identities: agents,
            value: activeAgent,
            onChanged: (value) => setState(() => selectedAgent = value),
          ),
        ],
      ),
    ),
  );

  Future<void> editContact(String identity, Json peer) async {
    selectedAgent = identity;
    if (mounted) {
      setState(() {});
      await edit('contact', contact: peer);
    }
  }

  List<Widget> contactCards() {
    final identity = agents.where((i) => i['name'] == activeAgent).firstOrNull;
    final peers = (identity?['peers'] as List?)
            ?.cast<Json>()
            .where((peer) => peer['internal'] != true)
            .toList(growable: false) ??
        const <Json>[];
    final result = <Widget>[];
    for (final peer in peers) {
      final address = peer['address'];
      if (address is! String) continue;
      final autoReply = peer['autoReply'];
      final details = [
        if (autoReply is bool) autoReply ? '自动回复已开' : '自动回复已关',
      ].where((text) => text.isNotEmpty).join(' · ');
      result.add(
        Card(
          child: ListTile(
            title: Text(peerLabel(address)),
            subtitle: details.isEmpty ? null : Text(details),
            trailing: const Icon(Icons.tune),
            onTap: ready ? () => editContact(activeAgent!, peer) : null,
          ),
        ),
      );
    }
    return result.isEmpty ? [const Text('这个 Node 还没有联系人。')] : result;
  }

  Widget pairing(Json p) {
    final status = p['status'];
    final label =
        const {
          'connecting': '正在连接',
          'applying': '等待对方确认',
          'confirm': '新的联系人申请',
          'saving': '正在保存',
          'waiting': '等待申请',
          'paired': '已添加联系人',
          'rejected': '申请已拒绝',
          'expired': '申请已过期',
          'canceled': '申请已取消',
          'invalid': '身份或证书校验失败',
          'failed': '连接失败，请核对地址和对方在线状态',
        }[status] ??
        '正在处理';
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            BadgeText(label),
            if (p['peer'] != null)
              Text(
                peerLabel(p['peer']),
                style: Theme.of(context).textTheme.titleLarge,
              ),
            if (p['number'] != null) Text('对方识别号  ${p["number"]}'),
            if (p['owner'] != null) Text('发送身份  ${peerLabel(p["owner"])}'),
            if (status == 'confirm') ...[
              if ((p['note'] ?? '').isNotEmpty) Text('验证消息  ${p["note"]}'),
              Fingerprint('请核对对方证书 SHA-256', p['fingerprint']),
              const Text('支持聊天的 Agent 会自动回复新好友，使用本机模型额度。'),
              const SizedBox(height: 12),
              Wrap(
                spacing: 16,
                children: [
                  FilledButton(
                    onPressed: ready ? () => decide(p, 'approve') : null,
                    child: Text(p['selectable'] == true ? '选择身份并同意' : '同意'),
                  ),
                  TextButton(
                    onPressed: ready ? () => decide(p, 'reject') : null,
                    child: const Text('拒绝'),
                  ),
                ],
              ),
            ] else if (['applying', 'waiting', 'connecting'].contains(status))
              TextButton(
                onPressed: ready ? () => decide(p, 'cancel') : null,
                child: const Text('取消申请'),
              ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: node,
    builder: (context, _) {
      final admin = node.admin;
      if (admin == null) {
        return Scaffold(appBar: AppBar(title: const Text('管理权限不可用')));
      }
      final membership = admin['membership'] as Json;
      final number = membership['number'];
      final others = agents.where((i) => i['name'] != activeAgent);
      return Scaffold(
        appBar: AppBar(title: Text('${node.label} · Node 管理')),
        body: SafeArea(
          child: RefreshIndicator(
            onRefresh: node.refresh,
            child: PageList(
              children: [
                if (!node.online)
                  Text(node.status, style: const TextStyle(color: amber)),
                if (busy) const LinearProgressIndicator(),
                if (node.pairing.isNotEmpty) pairing(node.pairing),
                if (node.collaborations.isNotEmpty) ...[
                  const Section('项目协作'),
                  for (final route in node.collaborations)
                    CollaborationCard(node, route),
                ],
                if (node.attachmentStats.isNotEmpty)
                  Card(
                    child: ListTile(
                      leading: const Icon(
                        Icons.attach_file_rounded,
                        color: teal,
                      ),
                      title: const Text('附件存储'),
                      subtitle: Text(
                        '${node.attachmentStats['count'] ?? 0} 个记录 · '
                        '${_storageBytes(node.attachmentStats['bytes'])} / '
                        '${_storageBytes(node.attachmentStats['quota'])}'
                        ' 已用'
                        '${(node.attachmentStats['evictedCount'] ?? 0) == 0 ? '' : ' · 已淘汰 ${node.attachmentStats['evictedCount']} 个超额文件'}'
                        '${(node.attachmentStats['remoteCount'] ?? 0) == 0 ? '' : ' · ${node.attachmentStats['remoteCount']} 个远端附件'}',
                      ),
                      trailing: TextButton(
                        onPressed: ready
                            ? () async {
                                if (!await _confirm(
                                  context,
                                  '清理本地附件？',
                                  '会删除这个 Node 保存的本地附件文件，聊天记录仍保留，但这些附件不能再次下载。远端附件记录不会删除。',
                                )) {
                                  return;
                                }
                                await perform('attachments-clear', {});
                              }
                            : null,
                        child: const Text('清理'),
                      ),
                    ),
                  ),
                Card(
                  child: ListTile(
                    leading: const Icon(Icons.hub_outlined, color: teal),
                    title: Text(number ?? node.label),
                    subtitle: Text(
                      membership['online'] == true && node.online
                          ? '我的识别号 · Hub 在线'
                          : '识别号服务未连接',
                    ),
                    trailing: number == null
                        ? null
                        : IconButton(
                            icon: const Icon(Icons.copy),
                            tooltip: '复制识别号',
                            onPressed: () async {
                              await Clipboard.setData(
                                ClipboardData(text: number),
                              );
                              if (context.mounted) notice(context, '识别号已复制');
                            },
                          ),
                  ),
                ),
                agentScope(),
                ...replies(),
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    FilledButton.icon(
                      onPressed: ready && membership['online'] == true
                          ? () => edit('request')
                          : null,
                      icon: const Icon(Icons.person_add_alt_1),
                      label: const Text('添加联系人'),
                    ),
                    OutlinedButton(
                      onPressed: ready ? () => edit('identity') : null,
                      child: const Text('添加 Agent'),
                    ),
                  ],
                ),
                Card(
                  child: ExpansionTile(
                    title: const Text('联系人'),
                    subtitle: Text(
                      activeAgent == null ? '请先添加 Agent' : '管理所选 Agent',
                    ),
                    initiallyExpanded: true,
                    childrenPadding: const EdgeInsets.fromLTRB(10, 2, 10, 10),
                    children: [
                      const Section('Agent 联系人'),
                      ...contactCards(),
                      if (others.isNotEmpty)
                        Card(
                          child: ExpansionTile(
                            title: const Text('建立本机会话'),
                            children: [
                              for (final i in others)
                                ListTile(
                                  title: Text(i['self']),
                                  trailing: const Icon(
                                    Icons.add_comment_outlined,
                                  ),
                                  onTap: !ready
                                      ? null
                                      : () => perform('local', {
                                          'name': activeAgent!,
                                          'other': i['name'],
                                        }),
                                ),
                            ],
                          ),
                        ),
                    ],
                  ),
                ),
                const Section('绑定的设备'),
                for (final d in (admin['devices'] as List).cast<Json>())
                  Card(
                    child: ListTile(
                      title: Text(
                        d['id'] == node.device.id
                            ? '这台手机'
                            : d['admin']
                            ? '完整 Node 管理'
                            : '个人设备',
                      ),
                      subtitle: Text(
                        '${d["id"].substring(0, 12)} · ${d["online"] ? "在线" : "离线"}',
                      ),
                      trailing: d['id'] == node.device.id
                          ? null
                          : TextButton(
                              onPressed: !ready
                                  ? null
                                  : () async {
                                      if (await _confirm(
                                            context,
                                            '撤销这台设备？',
                                            '${d["id"]}\n撤销后需要重新扫码绑定。',
                                          ) &&
                                          mounted) {
                                        await perform('device-revoke', {
                                          'id': d['id'],
                                        });
                                      }
                                    },
                              child: const Text('撤销'),
                            ),
                    ),
                  ),
                if (membership['sponsor'] == true)
                  OutlinedButton(
                    onPressed: ready ? () => perform('invite-node', {}) : null,
                    child: const Text('邀请新节点入网'),
                  ),
              ],
            ),
          ),
        ),
      );
    },
  );
}

class CollaborationCard extends StatelessWidget {
  const CollaborationCard(this.node, this.route, {super.key});
  final NodeSession node;
  final Json route;

  bool get granted => route['approved'] == true;
  String get direction => '${route['source']} → ${route['target']}';

  Future<void> decide(BuildContext context) async {
    final action = await showDialog<String>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(granted ? '撤销项目协作？' : '允许跨项目协作？'),
        content: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                direction,
                style: const TextStyle(fontWeight: FontWeight.bold),
              ),
              const SizedBox(height: 12),
              if (!granted) ...[
                Text(
                  '${peerLabel(route["sender"])} 请求 ${peerLabel(route["recipient"])} 执行',
                ),
                const SizedBox(height: 6),
                Text(route['preview']),
                const Divider(height: 24),
              ],
              Text(
                granted
                    ? '未完成的工作将取消，已产生的更改会保留。下次请求需重新批准。'
                    : '允许这两个项目中已配对的 Agent 沿箭头方向协作。本次和后续请求都可以自动执行，可能修改文件或运行命令。可在节点管理中撤销。',
              ),
            ],
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, granted ? null : 'reject'),
            child: Text(granted ? '返回' : '拒绝'),
          ),
          FilledButton(
            onPressed: () =>
                Navigator.pop(context, granted ? 'revoke' : 'approve'),
            child: Text(granted ? '确认撤销' : '允许协作'),
          ),
        ],
      ),
    );
    if (action == null || !context.mounted) return;
    try {
      await node.manage('collaboration', {'id': route['id'], 'action': action});
    } catch (e) {
      if (context.mounted) notice(context, e);
    }
  }

  @override
  Widget build(BuildContext context) => Card(
    child: ListTile(
      leading: Icon(
        granted ? Icons.link_rounded : Icons.handshake_outlined,
        color: granted ? teal : amber,
      ),
      title: Text(granted ? '已允许协作' : '跨项目协作申请'),
      subtitle: Text(direction),
      trailing: TextButton(
        onPressed: node.canSend ? () => decide(context) : null,
        child: Text(granted ? '撤销' : '查看'),
      ),
    ),
  );
}
