import 'dart:async';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'identity.dart';
import 'localization.dart';
import 'releases.dart';
import 'ui.dart';

class UpdateButton extends StatefulWidget {
  const UpdateButton({super.key, required this.bound});
  final bool bound;
  @override
  State<UpdateButton> createState() => _UpdateButtonState();
}

class _UpdateButtonState extends State<UpdateButton> {
  static const android = MethodChannel('dev.linkhub.link_app/updates');
  static DateTime? _last;
  AppRelease? release;
  bool busy = false;
  double? progress;

  @override
  void initState() {
    super.initState();
    autoCheck();
  }

  @override
  void didUpdateWidget(UpdateButton oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!oldWidget.bound) autoCheck();
  }

  void autoCheck() {
    if (!Platform.isAndroid || !widget.bound || busy) return;
    if (_last != null &&
        DateTime.now().difference(_last!) < const Duration(hours: 6)) {
      return;
    }
    _last = DateTime.now();
    unawaited(check(silent: true));
  }

  Future<void> check({bool silent = false}) async {
    if (busy) return;
    setState(() => busy = true);
    try {
      final info = (await android.invokeMapMethod<String, dynamic>('info'))!;
      final next = release ?? await AppRelease.check(info['abi'], info['code']);
      if (!mounted) return;
      setState(() => release = next);
      if (silent) return;
      if (next == null) {
        notice(
          context,
          tr(
            context,
            '当前版本 ${info["version"]}，未发现更新',
            'You are on ${info["version"]}. No update was found.',
          ),
        );
        return;
      }
      final ok = await showDialog<bool>(
        context: context,
        builder: (context) => AlertDialog(
          title: const LocalizedText('更新 Link', english: 'Update Link'),
          content: Text(
            tr(
              context,
              '从 GitHub Releases 下载 ${next.tag}（${(next.size / 1048576).toStringAsFixed(1)} MB）。校验后由 Android 确认安装。请保留现有应用。',
              'Download ${next.tag} (${(next.size / 1048576).toStringAsFixed(1)} MB) from GitHub Releases. Android will verify it before installation. Keep the existing app installed.',
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context),
              child: const LocalizedText('稍后', english: 'Later'),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(context, true),
              child: const LocalizedText('下载更新', english: 'Download update'),
            ),
          ],
        ),
      );
      if (ok != true || !mounted) return;
      if (await android.invokeMethod<bool>('authorize') != true) {
        if (mounted) {
          notice(
            context,
            tr(
              context,
              '在系统设置中允许 Link 安装应用后，请再次点击更新',
              'Allow Link to install apps in system settings, then tap update again.',
            ),
          );
        }
        return;
      }
      await next.download(File(info['file']), (value) {
        if (mounted && (progress == null || value - progress! > .01)) {
          setState(() => progress = value);
        }
      });
      if (mounted) await android.invokeMethod('install', {'code': next.code});
    } on PlatformException catch (e) {
      if (mounted && !silent) {
        notice(
          context,
          e.code == 'verify'
              ? tr(
                  context,
                  '包名、版本或签名不符，已停止更新',
                  'Package, version or signature mismatch. Update stopped.',
                )
              : tr(
                  context,
                  '无法启动系统安装程序',
                  'Could not start the system installer',
                ),
        );
      }
    } catch (e) {
      if (mounted && !silent) {
        notice(
          context,
          e is LinkError
              ? e
              : tr(
                  context,
                  '无法检查或下载更新，请检查网络',
                  'Could not check or download the update. Check the network.',
                ),
        );
      }
    } finally {
      if (mounted) {
        setState(() {
          busy = false;
          progress = null;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) => IconButton(
    tooltip: release == null
        ? tr(context, '检查更新', 'Check for updates')
        : tr(context, '有新版本', 'Update available'),
    onPressed: busy ? null : check,
    icon: busy && progress != null
        ? SizedBox.square(
            dimension: 24,
            child: CircularProgressIndicator(value: progress),
          )
        : Badge(
            isLabelVisible: release != null,
            child: const Icon(Icons.system_update_alt),
          ),
  );
}
