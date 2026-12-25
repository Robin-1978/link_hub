import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import 'cache.dart';
import 'identity.dart';
import 'session.dart';

class Workspace extends ChangeNotifier {
  Workspace({this.storage = const FlutterSecureStorage()});
  final FlutterSecureStorage storage;
  static const _prefix = 'link.device.';
  final sessions = <NodeSession>[];
  bool loading = true;
  String? warning;
  bool _disposed = false;
  int retention = 30;

  NodeSession _add(Device device) {
    final session = NodeSession(
      device,
      onApproved: save,
      cache: DeviceCache(storage, device.id, days: retention),
    );
    sessions.add(session);
    session.addListener(notifyListeners);
    return session;
  }

  Future<void> load() async {
    warning = null;
    try {
      final records = Map<String, String>.of(await storage.readAll());
      if (_disposed) return;
      final days = int.tryParse(records[retentionKey] ?? '');
      if (retentionOptions.contains(days)) retention = days!;
      for (final record in records.entries.where(
        (e) => e.key.startsWith(_prefix),
      )) {
        try {
          final device = Device.restore(record.value);
          if (record.key != '$_prefix${device.id}') {
            throw const FormatException();
          }
          if (sessions.any((s) => s.device.id == device.id)) continue;
          final session = _add(device);
          if (!device.pending) {
            await session.restore(records);
            if (!_disposed) unawaited(session.start());
          }
        } catch (_) {
          warning = '部分设备记录无法读取，请在所属节点核对授权';
        }
      }
    } catch (_) {
      warning = '无法打开设备安全存储，请解锁手机后重试';
    } finally {
      loading = false;
      if (!_disposed) notifyListeners();
    }
  }

  Future<void> save(Device device) async {
    try {
      await storage.write(
        key: '$_prefix${device.id}',
        value: device.serialize(),
      );
    } catch (_) {
      throw const LinkError('无法保存设备凭据，请检查安全存储');
    }
  }

  Future<NodeSession> remember(Device device) async {
    await save(device);
    if (_disposed) throw const LinkError('客户端已关闭');
    final session = _add(device);
    notifyListeners();
    return session;
  }

  Future<void> forget(NodeSession session) async {
    await session.cache!.clear(forget: true);
    await session.trimAttachmentFiles(clear: true);
    await storage.delete(key: '$_prefix${session.device.id}');
    if (_disposed) return;
    sessions.remove(session);
    session.dispose();
    notifyListeners();
  }

  Future<void> cachePolicy(int days, {bool clear = false}) async {
    if (!retentionOptions.contains(days)) throw const LinkError('无效的缓存期限');
    await storage.write(key: retentionKey, value: days.toString());
    retention = days;
    for (final session in sessions.toList()) {
      await session.configureCache(days, clear: clear);
    }
    if (!_disposed) notifyListeners();
  }

  Future<void> refresh() async {
    if (warning != null) await load();
    for (final session in sessions.toList()) {
      await session.expireCache();
    }
    await Future.wait([
      for (final s in sessions)
        if (!s.device.pending) s.refresh(),
    ]);
  }

  @override
  void dispose() {
    _disposed = true;
    for (final s in sessions) {
      s.dispose();
    }
    super.dispose();
  }
}
