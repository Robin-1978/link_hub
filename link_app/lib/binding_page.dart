import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:mobile_scanner/mobile_scanner.dart';

import 'enrollment.dart';
import 'identity.dart';
import 'localization.dart';
import 'session.dart';
import 'ui.dart';
import 'workspace.dart';

/// No network probe or credential is needed to prepare the first computer.
class SetupHelp extends StatelessWidget {
  const SetupHelp({super.key});

  @override
  Widget build(BuildContext context) => TextButton.icon(
    icon: const Icon(Icons.desktop_windows_outlined, size: 18),
    label: Text(tr(context, '电脑还没安装？', 'Set up your computer')),
    onPressed: () {
      const guide =
          'https://github.com/Robin-1978/link_hub/blob/main/docs/agent-setup.md';
      final prompt = tr(
        context,
        '请按 $guide 在本机检查并接入 Link Node。先检查已有服务和客户端，保留现有绑定、权限和项目设置。没有 Hub 时说明如何入网。完成后运行 doctor，在本机显示绑定二维码。令牌、密钥和二维码不要发进对话。',
        'Use $guide to check and set up Link Node on this computer. Check existing services and clients first. Preserve bindings, permissions and projects. Explain enrollment if there is no Hub. Run doctor and display the binding QR locally. Keep tokens, keys and QR codes out of chat.',
      );
      showModalBottomSheet<void>(
        context: context,
        showDragHandle: true,
        useSafeArea: true,
        builder: (sheet) => ListView(
          shrinkWrap: true,
          padding: const EdgeInsets.fromLTRB(22, 0, 22, 24),
          children: [
            Text(
              tr(context, '让电脑上的 Agent 帮你接入', 'Set up with your desktop Agent'),
              style: Theme.of(sheet).textTheme.titleLarge,
            ),
            const SizedBox(height: 12),
            Text(
              tr(
                context,
                '复制下方说明，在需要接入的电脑上交给 Codex 或 OpenCode。完成后回到这里扫码。',
                'Copy these instructions to Codex or OpenCode on the computer you want to connect. Return here to scan the QR code.',
              ),
            ),
            const SizedBox(height: 14),
            SelectableText(prompt, style: Theme.of(sheet).textTheme.bodyMedium),
            const SizedBox(height: 16),
            FilledButton.icon(
              icon: const Icon(Icons.copy_outlined),
              label: Text(tr(context, '复制安装说明', 'Copy setup instructions')),
              onPressed: () async {
                await Clipboard.setData(ClipboardData(text: prompt));
                if (sheet.mounted) Navigator.pop(sheet);
                if (context.mounted) {
                  notice(
                    context,
                    tr(context, '安装说明已复制', 'Setup instructions copied'),
                  );
                }
              },
            ),
          ],
        ),
      );
    },
  );
}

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
        notice(
          context,
          tr(
            context,
            '未能确认绑定结果。请到节点页核对凭据，再尝试连接。',
            'Could not confirm the binding. Check the credentials on the Node page and reconnect.',
          ),
        );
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
          title: const LocalizedText('绑定节点', english: 'Bind Node'),
          automaticallyImplyLeading: !busy,
        ),
        body: SafeArea(
          child: PageList(
            children: [
              if (endpoint == null) ...[
                Hint(
                  Icons.phonelink_lock_outlined,
                  tr(context, '首次绑定，扫一次即可', 'Scan once to bind'),
                  tr(
                    context,
                    '扫描本机网页「绑定 App」或终端 link_node bind-app 显示的二维码。绑定后自动重连。',
                    'Scan the QR code shown by the local “Bind App” page or link_node bind-app. Link reconnects automatically after binding.',
                  ),
                ),
                FilledButton.icon(
                  onPressed: scan,
                  icon: const Icon(Icons.qr_code_scanner),
                  label: const LocalizedText('扫描二维码', english: 'Scan QR code'),
                ),
                Text(
                  tr(
                    context,
                    '绑定码含一次性凭据，请勿发送给其他人。',
                    'The QR code contains one-time credentials. Do not share it.',
                  ),
                  style: TextStyle(color: scheme.onSurfaceVariant),
                ),
                const SetupHelp(),
              ] else ...[
                Section(tr(context, '确认绑定节点', 'Confirm Node binding')),
                Card(
                  child: ListTile(
                    contentPadding: const EdgeInsets.all(16),
                    leading: const Icon(Icons.dns_outlined, color: teal),
                    title: Text(endpoint.node),
                    subtitle: Text(
                      '${endpoint.hub} · ${tr(context, '完整 Node 管理', 'Full Node management')}',
                    ),
                    trailing: BadgeText(endpoint.access),
                  ),
                ),
                if (!busy) ...[
                  if (endpoint.admin)
                    LocalizedText(
                      '确认后，这台手机可以管理节点上的所有 Agent 和好友，并操作工作会话。',
                      english:
                          'After confirmation, this phone can manage all Agents and contacts on this Node and control work sessions.',
                    ),
                  Fingerprint(
                    tr(context, '节点证书 · SHA-256', 'Node certificate · SHA-256'),
                    endpoint.pin,
                  ),
                  Text(
                    tr(
                      context,
                      '请与电脑上的节点指纹逐段核对。只向自己信任的节点申请绑定。',
                      'Compare the Node fingerprint with the computer. Bind only to a Node you trust.',
                    ),
                    style: TextStyle(
                      color: scheme.onSurfaceVariant,
                      height: 1.5,
                    ),
                  ),
                  FilledButton(
                    onPressed: bind,
                    child: const LocalizedText(
                      '指纹一致，申请绑定',
                      english: 'Fingerprints match, request binding',
                    ),
                  ),
                  TextButton(
                    onPressed: () => setState(() => invitation = null),
                    child: const LocalizedText('重新扫码', english: 'Scan again'),
                  ),
                ] else ...[
                  const LinearProgressIndicator(),
                  if (device case final Device d) ...[
                    Fingerprint(
                      tr(
                        context,
                        '本机设备证书 · SHA-256',
                        'This device certificate · SHA-256',
                      ),
                      d.pin,
                    ),
                    Section(
                      tr(
                        context,
                        '等待节点所有者确认',
                        'Waiting for Node owner approval',
                      ),
                    ),
                    LocalizedText(
                      '请在电脑上逐段核对上方设备指纹，确认无误后允许绑定。',
                      english:
                          'Compare the device fingerprint on the computer and approve the binding when it matches.',
                      style: const TextStyle(height: 1.6),
                    ),
                  ] else
                    const LocalizedText(
                      '正在创建独立设备凭据…',
                      english: 'Creating an independent device credential…',
                    ),
                  TextButton(
                    onPressed: () {
                      enrollment.cancel();
                      Navigator.of(context).pop(false);
                    },
                    child: const LocalizedText('停止等待', english: 'Stop waiting'),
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
    appBar: AppBar(
      title: const LocalizedText('扫描设备绑定码', english: 'Scan Node binding QR'),
    ),
    body: MobileScanner(
      errorBuilder: (_, _) => Hint(
        Icons.no_photography_outlined,
        tr(context, '无法使用摄像头', 'Camera unavailable'),
        tr(
          context,
          '请在系统设置中允许 Link 使用相机后重试。',
          'Allow Link to use the camera in system settings, then try again.',
        ),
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
