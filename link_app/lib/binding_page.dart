import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:mobile_scanner/mobile_scanner.dart';

import 'enrollment.dart';
import 'identity.dart';
import 'session.dart';
import 'ui.dart';
import 'workspace.dart';

class BindingPage extends StatefulWidget {
  const BindingPage(this.workspace, {super.key});
  final Workspace workspace;
  @override
  State<BindingPage> createState() => _BindingPageState();
}

class _BindingPageState extends State<BindingPage> {
  final enrollment = Enrollment();
  Invitation? invitation;
  Device? device;
  bool busy = false;

  @override
  void dispose() {
    enrollment.cancel();
    super.dispose();
  }

  void preview(String data) {
    try {
      final parsed = Invitation.parse(data.trim());
      if (!parsed.endpoint.admin) {
        throw const LinkError('请使用 Node 控制台的绑定二维码绑定 Node');
      }
      FocusScope.of(context).unfocus();
      setState(() => invitation = parsed);
    } catch (e) {
      notice(context, e);
    }
  }

  Future<void> scan() async {
    final value = await Navigator.of(
      context,
    ).push<String>(MaterialPageRoute(builder: (_) => const _Scanner()));
    if (mounted && value != null) preview(value);
  }

  Future<void> bind() async {
    if (busy) return;
    final invite = invitation!;
    final workspace = widget.workspace;
    setState(() => busy = true);
    NodeSession? saved;
    try {
      final identity = await compute(generateDevice, invite.endpoint);
      if (!mounted) return;
      saved = await workspace.remember(identity);
      if (!mounted) return;
      setState(() => device = identity);
      final approved = await enrollment.request(invite, identity);
      if (!approved) {
        await workspace.forget(saved);
        saved = null;
        throw const LinkError('所属节点已拒绝申请');
      }
      final active = identity.approved();
      await workspace.save(active);
      saved.device = active;
      unawaited(saved.start());
      if (mounted) Navigator.of(context).pop(true);
    } catch (e) {
      if (!mounted) return;
      if (saved != null) {
        notice(context, '未能确认绑定结果。请到节点页核对凭据，再尝试连接。');
        Navigator.of(context).pop(false);
      } else {
        setState(() {
          busy = false;
          device = null;
          invitation = null;
        });
        notice(context, e);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final endpoint = invitation?.endpoint;
    return PopScope(
      canPop: !busy,
      child: Scaffold(
        appBar: AppBar(
          title: const Text('绑定节点'),
          automaticallyImplyLeading: !busy,
        ),
        body: SafeArea(
          child: PageList(
            children: [
              if (endpoint == null) ...[
                const Hint(
                  Icons.phonelink_lock_outlined,
                  '首次绑定，扫一次即可',
                  '扫描本机网页「绑定 App」或终端 link_node bind-app 显示的二维码。绑定后自动重连。',
                ),
                FilledButton.icon(
                  onPressed: scan,
                  icon: const Icon(Icons.qr_code_scanner),
                  label: const Text('扫描二维码'),
                ),
                Text(
                  '绑定码含一次性凭据，请勿发送给其他人。',
                  style: TextStyle(color: scheme.onSurfaceVariant),
                ),
              ] else ...[
                const Section('确认绑定节点'),
                Card(
                  child: ListTile(
                    contentPadding: const EdgeInsets.all(16),
                    leading: const Icon(Icons.dns_outlined, color: teal),
                    title: Text(endpoint.node),
                    subtitle: Text('${endpoint.hub} · 完整 Node 管理'),
                    trailing: BadgeText(endpoint.access),
                  ),
                ),
                if (!busy) ...[
                  if (endpoint.admin)
                    const Text('确认后，这台手机可以使用节点的所有身份、审批申请并管理任务权限。'),
                  Fingerprint('节点证书 · SHA-256', endpoint.pin),
                  Text(
                    '请与电脑上的节点指纹逐段核对。只向自己信任的节点申请绑定。',
                    style: TextStyle(
                      color: scheme.onSurfaceVariant,
                      height: 1.5,
                    ),
                  ),
                  FilledButton(onPressed: bind, child: const Text('指纹一致，申请绑定')),
                  TextButton(
                    onPressed: () => setState(() => invitation = null),
                    child: const Text('重新扫码'),
                  ),
                ] else ...[
                  const LinearProgressIndicator(),
                  if (device case final Device d) ...[
                    Fingerprint('本机设备证书 · SHA-256', d.pin),
                    const Section('等待节点所有者确认'),
                    const Text(
                      '请在电脑上逐段核对上方设备指纹，确认无误后允许绑定。',
                      style: TextStyle(height: 1.6),
                    ),
                  ] else
                    const Text('正在创建独立设备凭据…'),
                  TextButton(
                    onPressed: () {
                      enrollment.cancel();
                      Navigator.of(context).pop(false);
                    },
                    child: const Text('停止等待'),
                  ),
                ],
              ],
            ],
          ),
        ),
      ),
    );
  }
}

class _Scanner extends StatefulWidget {
  const _Scanner();
  @override
  State<_Scanner> createState() => _ScannerState();
}

class _ScannerState extends State<_Scanner> {
  bool done = false;
  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('扫描设备绑定码')),
    body: MobileScanner(
      errorBuilder: (_, _) => const Hint(
        Icons.no_photography_outlined,
        '无法使用摄像头',
        '请在系统设置中允许 Link 使用相机后重试。',
      ),
      onDetect: (capture) {
        for (final barcode in capture.barcodes) {
          final value = barcode.rawValue;
          if (!done &&
              mounted &&
              value != null &&
              barcode.format == BarcodeFormat.qrCode) {
            done = true;
            Navigator.of(context).pop(value);
            return;
          }
        }
      },
    ),
  );
}
