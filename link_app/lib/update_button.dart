import 'dart:async';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'identity.dart';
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
        notice(context, '当前版本 ${info["version"]}，未发现更新');
        return;
      }
      final ok = await showDialog<bool>(
        context: context,
        builder: (context) => AlertDialog(
          title: const Text('更新 Link'),
          content: Text(
            '从 GitHub Releases 下载 ${next.tag}（${(next.size / 1048576).toStringAsFixed(1)} MB）。校验后由 Android 确认安装。请保留现有应用。',
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context),
              child: const Text('稍后'),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(context, true),
              child: const Text('下载更新'),
            ),
          ],
        ),
      );
      if (ok != true || !mounted) return;
      if (await android.invokeMethod<bool>('authorize') != true) {
        if (mounted) notice(context, '在系统设置中允许 Link 安装应用后，请再次点击更新');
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
        notice(context, e.code == 'verify' ? '包名、版本或签名不符，已停止更新' : '无法启动系统安装程序');
      }
    } catch (e) {
      if (mounted && !silent) {
        notice(context, e is LinkError ? e : '无法检查或下载更新，请检查网络');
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
    tooltip: release == null ? '检查更新' : '有新版本',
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
