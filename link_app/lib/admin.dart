import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'identity.dart';
import 'session.dart';
import 'ui.dart';
import 'wire.dart';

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
  const IdentitySwitch(this.node, {super.key});
  final NodeSession node;

  @override
  Widget build(BuildContext context) => DropdownButtonFormField<String>(
    key: ValueKey(node.address),
    decoration: InputDecoration(
      labelText: '当前操作身份',
      helperText: node.awaitingReceipt ? '请先确认当前身份的发送结果' : null,
    ),
    isExpanded: true,
    initialValue: node.actor,
    items: [
      for (final identity in node.identities)
        DropdownMenuItem(
          value: identity['name'],
          child: Text(
            '${identity["self"]} · ${identity["human"] ? "个人" : identity["runner"] ?? "MCP"}',
            overflow: TextOverflow.ellipsis,
          ),
        ),
    ],
    onChanged: !node.online || node.awaitingReceipt
        ? null
        : (value) async {
            if (value == null) return;
            try {
              await node.selectIdentity(value);
            } catch (e) {
              if (context.mounted) notice(context, e);
            }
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
    final actor = node.actor;
    final address = node.address;
    final fields = switch (operation) {
      'request' => ('添加联系人', '识别号或地址', '3821-9654 或 alpha/project-a'),
      'identity' => ('添加 Agent', 'Agent 名称', '以小写字母开头，可包含数字和连字符'),
      _ => ('联系人权限', '允许的任务能力', '例如 review, inspect'),
    };
    String value =
        (contact?['allowedIncomingTasks'] as List?)?.join(', ') ?? '';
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
                contact == null ? address : '${contact["address"]} → $address',
              ),
              if (autoReply != null)
                StatefulBuilder(
                  builder: (context, rebuild) => SwitchListTile(
                    contentPadding: EdgeInsets.zero,
                    title: const Text('私信自动回复'),
                    subtitle: const Text('新私信会唤醒本机 Agent，使用本机模型额度。任务须另行授权。'),
                    value: autoReply!,
                    onChanged: (v) => rebuild(() => autoReply = v),
                  ),
                ),
              const SizedBox(height: 18),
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
              ] else if (contact != null)
                const Text('留空仅允许消息。能力用逗号分隔，已配置的后台 Agent 可能自动执行这些任务。')
              else
                const Text('节点将在本机创建 MCP 配置。新 Agent 默认没有联系人或后台运行器。'),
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
      final skills = value
          .split(RegExp(r'[,，\s]+'))
          .where((s) => s.isNotEmpty)
          .toSet();
      final remove = result == 'remove';
      if (!remove && !skills.every(Wire.skill.hasMatch)) {
        return notice(context, '请核对任务能力名');
      }
      if (remove &&
          !await _confirm(
            context,
            '移除联系人？',
            '将从 $address 移除 ${contact!["address"]}，保留历史记录。',
          )) {
        return;
      }
      if (mounted) {
        await perform(operation, {
          'name': actor,
          'address': contact!['address'],
          'allowed': remove ? null : skills.toList(),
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
            for (final i in node.identities)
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
              Text(p['peer'], style: Theme.of(context).textTheme.titleLarge),
            if (p['number'] != null) Text('对方识别号  ${p["number"]}'),
            if (p['owner'] != null) Text('本机身份  ${p["owner"]}'),
            if (status == 'confirm') ...[
              if ((p['note'] ?? '').isNotEmpty) Text('验证消息  ${p["note"]}'),
              Fingerprint('请核对对方证书 SHA-256', p['fingerprint']),
              const Text('新联系人仅允许收发消息。已有联系人的权限保持不变。'),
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
      final others = node.identities.where((i) => i['name'] != node.actor);
      return Scaffold(
        appBar: AppBar(title: Text('${node.label} · 节点管理')),
        body: SafeArea(
          child: RefreshIndicator(
            onRefresh: node.refresh,
            child: PageList(
              children: [
                if (!node.online)
                  Text(node.status, style: const TextStyle(color: amber)),
                if (busy) const LinearProgressIndicator(),
                if (node.pairing.isNotEmpty) pairing(node.pairing),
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
                IdentitySwitch(node),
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
                const Section('联系人权限'),
                for (final peer in node.peers)
                  Card(
                    child: ListTile(
                      title: Text(peer['address']),
                      subtitle: Text(
                        [
                          if (peer['autoReply'] == true) '私信自动回复',
                          if ((peer['allowedIncomingTasks'] as List).isNotEmpty)
                            '允许 ${(peer["allowedIncomingTasks"] as List).join(", ")}'
                          else if (peer['autoReply'] != true)
                            '仅消息',
                        ].join(' · '),
                      ),
                      trailing: const Icon(Icons.tune),
                      onTap: ready
                          ? () => edit('contact', contact: peer)
                          : null,
                    ),
                  ),
                if (node.peers.isEmpty) const Text('这个身份还没有联系人。'),
                if (others.isNotEmpty)
                  Card(
                    child: ExpansionTile(
                      title: const Text('建立本机会话'),
                      children: [
                        for (final i in others)
                          ListTile(
                            title: Text(i['self']),
                            trailing: const Icon(Icons.add_comment_outlined),
                            onTap: !ready
                                ? null
                                : () => perform('local', {
                                    'name': node.actor,
                                    'other': i['name'],
                                  }),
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
                            ? '管理员'
                            : '个人设备',
                      ),
                      subtitle: Text(
                        '${d["owner"]} · ${d["id"].substring(0, 12)} · ${d["online"] ? "在线" : "离线"}',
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
