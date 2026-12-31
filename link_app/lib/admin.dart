import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'development.dart';
import 'identity.dart';
import 'localization.dart';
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
            child: const LocalizedText('返回', english: 'Back'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const LocalizedText('确定', english: 'Confirm'),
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
      labelText: tr(context, '选择 Agent', 'Select Agent'),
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

  String? get activeAgent =>
      agents.any((identity) => identity['name'] == selectedAgent)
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
            title: const LocalizedText('邀请新节点入网', english: 'Invite a Node'),
            content: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                LocalizedText(
                  '将链接粘贴到新节点的「加入 Hub」。仅限一个节点，5 分钟内有效。',
                  english:
                      'Paste this link into “Join Hub” on the new Node. It works for one Node and expires in 5 minutes.',
                ),
                const SizedBox(height: 16),
                SelectableText(result['link']),
              ],
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.pop(context),
                child: const LocalizedText('关闭', english: 'Close'),
              ),
            ],
          ),
        );
      } else if (operation != 'decision') {
        notice(
          context,
          operation == 'request'
              ? tr(
                  context,
                  '已提交申请，请查看配对状态',
                  'Request sent. Check the pairing status',
                )
              : tr(context, '节点已更新', 'Node updated'),
        );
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
      notice(context, tr(context, '请先添加 Agent', 'Add an Agent first'));
      return;
    }
    final address = '${node.label}/$actor';
    final fields = switch (operation) {
      'request' => (
        tr(context, '添加联系人', 'Add contact'),
        tr(context, '识别号或地址', 'Number or address'),
        '3821-9654 or alpha/project-a',
      ),
      'identity' => (
        tr(context, '添加 Agent', 'Add Agent'),
        tr(context, 'Agent 名称', 'Agent name'),
        'Starts with a lowercase letter. Numbers and hyphens are allowed',
      ),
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
                    title: LocalizedText(
                      '私信自动回复',
                      english: 'Private-message auto-reply',
                    ),
                    subtitle: LocalizedText(
                      '新私信会唤醒本机 Agent，使用本机模型额度。',
                      english:
                          'New private messages wake the local Agent and use its model quota.',
                    ),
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
                  decoration: InputDecoration(
                    labelText: tr(
                      context,
                      '验证消息（选填）',
                      'Verification message (optional)',
                    ),
                  ),
                ),
                LocalizedText(
                  '只填识别号时由对方选择接收身份。申请和验证消息经过 Hub。',
                  english:
                      'When you enter only a number, the other side chooses the receiving identity. Requests and verification messages go through the Hub.',
                ),
              ] else if (contact == null)
                LocalizedText(
                  '节点会在本机建立接入配置。新 Agent 会自动连接本机管理员，其他联系人需单独添加。',
                  english:
                      'The Node creates this local connection. New Agents connect to the local administrator automatically. Other contacts must be added separately.',
                ),
            ],
          ),
        ),
        actions: [
          if (contact != null)
            TextButton(
              onPressed: () => Navigator.pop(context, 'remove'),
              child: const LocalizedText(
                '移除联系人',
                english: 'Remove contact',
                style: TextStyle(color: amber),
              ),
            ),
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: const LocalizedText('取消', english: 'Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, 'save'),
            child: Text(
              tr(
                context,
                operation == 'request' ? '发送申请' : '保存',
                operation == 'request' ? 'Send request' : 'Save',
              ),
            ),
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
      if (!Wire.name.hasMatch(value)) {
        return notice(
          context,
          tr(context, '请核对 Agent 名称', 'Check the Agent name'),
        );
      }
      await perform(operation, {'name': value, 'human': false});
    } else {
      if (value.isEmpty) {
        return notice(
          context,
          tr(context, '请输入识别号或地址', 'Enter a number or address'),
        );
      }
      await perform(operation, {'name': actor, 'target': value, 'note': note});
    }
  }

  Future<void> decide(Json p, String action) async {
    String? name;
    if (action == 'approve' && p['selectable'] == true) {
      name = await showDialog<String>(
        context: context,
        builder: (context) => SimpleDialog(
          title: const LocalizedText(
            '选择接收申请的身份',
            english: 'Choose the identity that receives the request',
          ),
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
        const Section('自动回复', english: 'Auto-reply'),
        Card(
          child: ListTile(
            title: const LocalizedText(
              '手机消息自动回复',
              english: 'Phone message auto-reply',
            ),
            subtitle: Text(
              tr(
                context,
                '${agentName(identity['name'])} 尚未建立手机联系人关系',
                '${agentName(identity['name'])} has no phone contact relationship yet',
              ),
            ),
          ),
        ),
      ];
    }
    return [
      const Section('自动回复', english: 'Auto-reply'),
      Card(
        child: SwitchListTile(
          title: const LocalizedText(
            '手机消息自动回复',
            english: 'Phone message auto-reply',
          ),
          subtitle: Text(
            enabled
                ? tr(
                    context,
                    '发给 ${agentName(identity['name'])} 的消息会自动回复',
                    'Messages to ${agentName(identity['name'])} get an automatic reply',
                  )
                : tr(
                    context,
                    '发给 ${agentName(identity['name'])} 的消息只进入收件箱',
                    'Messages to ${agentName(identity['name'])} go to the inbox only',
                  ),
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
        tr(
          context,
          '回复会使用电脑上的模型额度。',
          'Replies use the model quota on the computer.',
        ),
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
          const LocalizedText(
            '当前 Agent',
            english: 'Current Agent',
            style: TextStyle(fontWeight: FontWeight.bold),
          ),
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
    final peers =
        (identity?['peers'] as List?)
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
        if (autoReply is bool)
          autoReply
              ? tr(context, '自动回复已开', 'Auto-reply on')
              : tr(context, '自动回复已关', 'Auto-reply off'),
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
    return result.isEmpty
        ? [
            const LocalizedText(
              '这个 Node 还没有联系人。',
              english: 'This Node has no contacts yet.',
            ),
          ]
        : result;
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
    final english =
        const {
          'connecting': 'Connecting',
          'applying': 'Waiting for confirmation',
          'confirm': 'New contact request',
          'saving': 'Saving',
          'waiting': 'Waiting for request',
          'paired': 'Contact added',
          'rejected': 'Request rejected',
          'expired': 'Request expired',
          'canceled': 'Request canceled',
          'invalid': 'Identity or certificate verification failed',
          'failed':
              'Connection failed. Check the address and whether the other side is online',
        }[status] ??
        'Processing';
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            BadgeText(tr(context, label, english)),
            if (p['peer'] != null)
              Text(
                peerLabel(p['peer']),
                style: Theme.of(context).textTheme.titleLarge,
              ),
            if (p['number'] != null)
              Text(
                tr(
                  context,
                  '对方识别号  ${p["number"]}',
                  'Peer number  ${p["number"]}',
                ),
              ),
            if (p['owner'] != null)
              Text(
                tr(
                  context,
                  '发送身份  ${peerLabel(p["owner"])}',
                  'Sender identity  ${peerLabel(p["owner"])}',
                ),
              ),
            if (status == 'confirm') ...[
              if ((p['note'] ?? '').isNotEmpty)
                Text(
                  tr(
                    context,
                    '验证消息  ${p["note"]}',
                    'Verification  ${p["note"]}',
                  ),
                ),
              Fingerprint(
                tr(
                  context,
                  '请核对对方证书 SHA-256',
                  'Verify the peer certificate SHA-256',
                ),
                p['fingerprint'],
              ),
              const LocalizedText(
                '支持聊天的 Agent 会自动回复新好友，使用本机模型额度。',
                english:
                    'Agents that support chat can automatically reply to new contacts using the local model quota.',
              ),
              const SizedBox(height: 12),
              Wrap(
                spacing: 16,
                children: [
                  FilledButton(
                    onPressed: ready ? () => decide(p, 'approve') : null,
                    child: Text(
                      tr(
                        context,
                        p['selectable'] == true ? '选择身份并同意' : '同意',
                        p['selectable'] == true
                            ? 'Choose identity and approve'
                            : 'Approve',
                      ),
                    ),
                  ),
                  TextButton(
                    onPressed: ready ? () => decide(p, 'reject') : null,
                    child: const LocalizedText('拒绝', english: 'Reject'),
                  ),
                ],
              ),
            ] else if (['applying', 'waiting', 'connecting'].contains(status))
              TextButton(
                onPressed: ready ? () => decide(p, 'cancel') : null,
                child: const LocalizedText('取消申请', english: 'Cancel request'),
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
        return Scaffold(
          appBar: AppBar(
            title: const LocalizedText(
              '管理权限不可用',
              english: 'Management access unavailable',
            ),
          ),
        );
      }
      final membership = admin['membership'] as Json;
      final number = membership['number'];
      final others = agents.where((i) => i['name'] != activeAgent);
      final devices = (admin['devices'] as List).cast<Json>();
      return Scaffold(
        appBar: AppBar(
          title: Text(
            '${node.label} · ${tr(context, 'Node 管理', 'Node management')}',
          ),
        ),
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
                  const Section('项目协作', english: 'Project collaboration'),
                  for (final route in node.collaborations)
                    CollaborationCard(node, route),
                ],
                if (node.attachmentStats.isNotEmpty)
                  Card(
                    child: ExpansionTile(
                      leading: const Icon(
                        Icons.attach_file_rounded,
                        color: teal,
                      ),
                      title: const LocalizedText(
                        '附件存储',
                        english: 'Attachment storage',
                      ),
                      subtitle: Text(
                        '${node.attachmentStats['count'] ?? 0} ${tr(context, '个记录', 'records')} · '
                        '${_storageBytes(node.attachmentStats['bytes'])} / '
                        '${_storageBytes(node.attachmentStats['quota'])}'
                        ' ${tr(context, '已用', 'used')}'
                        '${(node.attachmentStats['evictedCount'] ?? 0) == 0 ? '' : tr(context, ' · 已淘汰 ${node.attachmentStats['evictedCount']} 个超额文件', ' · evicted ${node.attachmentStats['evictedCount']} over-quota files')}'
                        '${(node.attachmentStats['remoteCount'] ?? 0) == 0 ? '' : tr(context, ' · ${node.attachmentStats['remoteCount']} 个远端附件', ' · ${node.attachmentStats['remoteCount']} remote attachments')}',
                      ),
                      children: [
                        ListTile(
                          leading: const Icon(Icons.delete_outline_rounded),
                          title: const LocalizedText(
                            '清理本地附件',
                            english: 'Clear local attachments',
                          ),
                          subtitle: const LocalizedText(
                            '保留待投递文件。手机和工作区中的副本需单独清理。',
                            english:
                                'Pending files are protected. Phone and workspace copies are separate.',
                          ),
                          trailing: TextButton(
                            onPressed: ready
                                ? () async {
                                    if (!await _confirm(
                                      context,
                                      tr(
                                        context,
                                        '清理本地附件？',
                                        'Clear local attachments?',
                                      ),
                                      tr(
                                        context,
                                        '清理后，已删除的文件无法从本节点重新下载。待投递文件、消息和其他位置的副本会保留。工作区副本在下次接收附件时清理七天前的文件。',
                                        'Removed files can no longer be downloaded from this Node. Pending files and messages stay. Workspace copies older than seven days are cleared on the next upload.',
                                      ),
                                    )) {
                                      return;
                                    }
                                    await perform('attachments-clear', {});
                                  }
                                : null,
                            child: const LocalizedText('清理', english: 'Clear'),
                          ),
                        ),
                      ],
                    ),
                  ),
                Card(
                  child: ListTile(
                    leading: const Icon(Icons.hub_outlined, color: teal),
                    title: Text(number ?? node.label),
                    subtitle: Text(
                      membership['online'] == true && node.online
                          ? tr(
                              context,
                              '我的识别号 · Hub 在线',
                              'My number · Hub online',
                            )
                          : tr(
                              context,
                              '识别号服务未连接',
                              'Number service disconnected',
                            ),
                    ),
                    trailing: number == null
                        ? null
                        : IconButton(
                            icon: const Icon(Icons.copy),
                            tooltip: tr(context, '复制识别号', 'Copy number'),
                            onPressed: () async {
                              await Clipboard.setData(
                                ClipboardData(text: number),
                              );
                              if (context.mounted) {
                                notice(
                                  context,
                                  tr(context, '识别号已复制', 'Number copied'),
                                );
                              }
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
                      label: const LocalizedText(
                        '添加联系人',
                        english: 'Add contact',
                      ),
                    ),
                    OutlinedButton(
                      onPressed: ready ? () => edit('identity') : null,
                      child: const LocalizedText(
                        '添加 Agent',
                        english: 'Add Agent',
                      ),
                    ),
                  ],
                ),
                Card(
                  child: ExpansionTile(
                    title: const LocalizedText('联系人', english: 'Contacts'),
                    subtitle: Text(
                      activeAgent == null
                          ? tr(context, '请先添加 Agent', 'Add an Agent first')
                          : tr(context, '管理所选 Agent', 'Manage selected Agent'),
                    ),
                    initiallyExpanded: true,
                    childrenPadding: const EdgeInsets.fromLTRB(10, 2, 10, 10),
                    children: [
                      const Section('Agent 联系人', english: 'Agent contacts'),
                      ...contactCards(),
                      if (others.isNotEmpty)
                        Card(
                          child: ExpansionTile(
                            title: const LocalizedText(
                              '建立本机会话',
                              english: 'Create local session',
                            ),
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
                Card(
                  child: ExpansionTile(
                    leading: const Icon(Icons.devices_outlined),
                    title: const LocalizedText(
                      '设备与安全',
                      english: 'Devices and security',
                    ),
                    subtitle: Text(
                      tr(
                        context,
                        '${devices.length} 台已绑定设备',
                        '${devices.length} bound device(s)',
                      ),
                    ),
                    initiallyExpanded: false,
                    children: [
                      for (final d in devices)
                        ListTile(
                          title: Text(
                            d['id'] == node.device.id
                                ? tr(context, '这台手机', 'This phone')
                                : d['admin']
                                ? tr(
                                    context,
                                    '完整 Node 管理',
                                    'Full Node management',
                                  )
                                : tr(context, '个人设备', 'Personal device'),
                          ),
                          subtitle: Text(
                            '${d["id"].substring(0, 12)} · ${d["online"] ? tr(context, "在线", "Online") : tr(context, "离线", "Offline")}',
                          ),
                          trailing: d['id'] == node.device.id
                              ? null
                              : TextButton(
                                  onPressed: !ready
                                      ? null
                                      : () async {
                                          if (await _confirm(
                                                context,
                                                tr(
                                                  context,
                                                  '撤销这台设备？',
                                                  'Revoke this device?',
                                                ),
                                                '${d["id"]}\n${tr(context, "撤销后需要重新扫码绑定。", "Scan again to bind it after revocation.")}',
                                              ) &&
                                              mounted) {
                                            await perform('device-revoke', {
                                              'id': d['id'],
                                            });
                                          }
                                        },
                                  child: const LocalizedText(
                                    '撤销',
                                    english: 'Revoke',
                                  ),
                                ),
                        ),
                    ],
                  ),
                ),
                if (membership['sponsor'] == true)
                  OutlinedButton(
                    onPressed: ready ? () => perform('invite-node', {}) : null,
                    child: const LocalizedText(
                      '邀请新节点入网',
                      english: 'Invite a Node',
                    ),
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
        title: Text(
          tr(
            context,
            granted ? '撤销项目协作？' : '允许跨项目协作？',
            granted
                ? 'Revoke project collaboration?'
                : 'Allow cross-project collaboration?',
          ),
        ),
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
                  tr(
                    context,
                    '${peerLabel(route["sender"])} 请求 ${peerLabel(route["recipient"])} 执行',
                    '${peerLabel(route["sender"])} asks ${peerLabel(route["recipient"])} to execute',
                  ),
                ),
                const SizedBox(height: 6),
                if (route['project'] case final String project)
                  Text(tr(context, '执行目录 · $project', 'Project · $project')),
                Text(route['preview']),
                const Divider(height: 24),
              ],
              Text(
                granted
                    ? tr(
                        context,
                        '未完成的工作将取消，已产生的更改会保留。下次请求需重新批准。',
                        'Incomplete work will be canceled and existing changes will remain. The next request needs approval again.',
                      )
                    : tr(
                        context,
                        '允许这两个项目中已配对的 Agent 沿箭头方向协作。本次和后续请求都可以自动执行，可能修改文件或运行命令。可在节点管理中撤销。',
                        'Allow paired Agents in these projects to collaborate in the shown direction. This and later requests may run automatically, modify files or run commands. You can revoke this in Node management.',
                      ),
              ),
            ],
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, granted ? null : 'reject'),
            child: Text(
              tr(context, granted ? '返回' : '拒绝', granted ? 'Back' : 'Reject'),
            ),
          ),
          FilledButton(
            onPressed: () =>
                Navigator.pop(context, granted ? 'revoke' : 'approve'),
            child: Text(
              tr(
                context,
                granted ? '确认撤销' : '允许协作',
                granted ? 'Confirm revoke' : 'Allow collaboration',
              ),
            ),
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
      title: Text(
        tr(
          context,
          granted ? '已允许协作' : '跨项目协作申请',
          granted
              ? 'Collaboration allowed'
              : 'Cross-project collaboration request',
        ),
      ),
      subtitle: Text(direction),
      trailing: TextButton(
        onPressed: node.canSend ? () => decide(context) : null,
        child: Text(
          tr(context, granted ? '撤销' : '查看', granted ? 'Revoke' : 'Review'),
        ),
      ),
    ),
  );
}
