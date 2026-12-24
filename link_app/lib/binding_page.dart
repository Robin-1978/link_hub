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
  final input = TextEditingController();
  final enrollment = Enrollment();
  Invitation? invitation;
  Device? device;
  bool busy = false;

  @override
  void dispose() {
    enrollment.cancel();
    input.dispose();
    super.dispose();
  }

  void preview(String data) {
    try {
      final parsed = Invitation.parse(data.trim());
      FocusScope.of(context).unfocus();
      input.clear();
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
                  '从节点控制台开始',
                  '在电脑上选择个人身份，打开「设备授权」，生成有效期 5 分钟的绑定码。',
                ),
                FilledButton.icon(
                  onPressed: scan,
                  icon: const Icon(Icons.qr_code_scanner),
                  label: const Text('扫描二维码'),
                ),
                const Section('或粘贴绑定码'),
                TextField(
                  controller: input,
                  maxLines: 4,
                  minLines: 4,
                  maxLength: 4096,
                  enableSuggestions: false,
                  autocorrect: false,
                  enableIMEPersonalizedLearning: false,
                  style: const TextStyle(fontFamily: 'monospace', fontSize: 13),
                  decoration: const InputDecoration(
                    hintText: '粘贴控制台复制的完整绑定内容',
                    counterText: '',
                  ),
                ),
                OutlinedButton(
                  onPressed: () => preview(input.text),
                  child: const Text('查看绑定信息'),
                ),
                const Text(
                  '绑定码含一次性凭据，请勿发送给其他人。',
                  style: TextStyle(color: muted),
                ),
              ] else ...[
                const Section('确认所属身份'),
                Card(
                  child: ListTile(
                    contentPadding: const EdgeInsets.all(16),
                    leading: const Icon(Icons.dns_outlined, color: teal),
                    title: Text(endpoint.address),
                    subtitle: Text(endpoint.hub),
                    trailing: BadgeText(endpoint.writable ? '可收发' : '只读'),
                  ),
                ),
                if (!busy) ...[
                  Fingerprint('节点证书 · SHA-256', endpoint.pin),
                  const Text(
                    '请与电脑上的节点指纹逐段核对。只向自己信任的节点申请绑定。',
                    style: TextStyle(color: muted, height: 1.5),
                  ),
                  FilledButton(onPressed: bind, child: const Text('指纹一致，申请绑定')),
                  TextButton(
                    onPressed: () => setState(() => invitation = null),
                    child: const Text('重新输入'),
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
        '请允许相机权限，或返回粘贴绑定码。',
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
