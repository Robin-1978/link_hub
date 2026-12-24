import 'dart:async';
import 'dart:math';

import 'package:flutter/foundation.dart';

import 'channel.dart';
import 'identity.dart';
import 'wire.dart';

class History {
  final List<Json> events;
  final int? before;
  History(this.events, this.before);

  factory History.read(Json page) =>
      History((page['events'] as List).cast<Json>(), page['nextBefore']);

  History prepend(History older) {
    final ids = events.map((e) => e['eventId']).toSet();
    return History([
      ...older.events.where((e) => !ids.contains(e['eventId'])),
      ...events,
    ], older.before);
  }
}

class NodeSession extends ChangeNotifier {
  NodeSession(this.device, {this.connect = connectDevice, this.onApproved});
  Device device;
  final Future<Channel> Function(Device) connect;
  final Future<void> Function(Device)? onApproved;
  String get address => device.endpoint.address;
  String get label => device.endpoint.node;
  String status = '未连接';
  DateTime? synced;
  bool online = false;
  bool connecting = false;
  bool writable = false;
  bool get canSend => online && writable;
  List<Json> peers = [];
  List<String> rooms = [];
  List<String> get conversations => [
    for (final peer in peers) peer['address'] as String,
    for (final room in rooms) '#$room',
  ];
  final history = <String, History>{};
  final _outstanding = <String, Json>{};
  Json? outstanding(String peer) => _outstanding[peer];
  int revision = 0;

  Channel? _channel;
  Timer? _retry;
  bool _disposed = false;
  bool _syncing = false;
  bool _changed = false;
  int _attempt = 0;

  void _notify() {
    if (!_disposed) notifyListeners();
  }

  Future<void> start() async {
    if (connecting || online || _disposed) return;
    _retry?.cancel();
    connecting = true;
    status = '连接中';
    _notify();
    try {
      final channel = await connect(device);
      if (_disposed) {
        channel.close();
        return;
      }
      _channel = channel;
      channel.closed.then((error) {
        if (_channel == channel) _disconnect(error);
      });
      channel.changes.listen((_) {
        if (_channel == channel) {
          _changed = true;
          if (online) unawaited(refresh());
        }
      });
      final snapshot = await channel.call(Wire.eventsSubscribe);
      if (channel != _channel) return;
      _apply(snapshot);
      if (device.pending) {
        final approved = device.approved();
        await onApproved?.call(approved);
        if (_channel != channel) return;
        device = approved;
      }
      connecting = false;
      online = true;
      status = '在线';
      _notify();
      await _sync(channel, initial: true);
    } catch (e) {
      if (connecting) _disconnect(_problem(e));
    }
  }

  LinkError _problem(Object e) =>
      e is LinkError ? e : const LinkError('连接或同步失败，请检查设备授权');

  void _disconnect(LinkError error) {
    if (_disposed) return;
    final channel = _channel;
    _channel = null;
    channel?.close();
    online = connecting = _syncing = _changed = false;
    status = error.message;
    _retry?.cancel();
    if (error.retry && !device.pending && _attempt < 7) {
      final seconds = min(30, 1 << _attempt++);
      status += ' · $seconds 秒后重试';
      _retry = Timer(Duration(seconds: seconds), start);
    }
    _notify();
  }

  void _apply(Json snapshot) {
    if (snapshot['self'] != address ||
        snapshot['human'] != true ||
        snapshot['name'] != device.endpoint.owner) {
      throw const LinkError('节点返回的身份与本机绑定不一致');
    }
    writable = snapshot['writable'] == true && device.endpoint.writable;
    peers = (snapshot['peers'] as List).cast<Json>();
    rooms = (snapshot['rooms'] as List).cast<String>();
    final visible = conversations.toSet();
    history.removeWhere((peer, _) => !visible.contains(peer));
    _outstanding.removeWhere((peer, _) => !visible.contains(peer));
  }

  Future<void> refresh() async {
    if (!online) {
      _attempt = 0;
      return start();
    }
    _changed = true;
    await _sync(_channel!);
  }

  // Coalesce notifications. A receipt can change without introducing a new ID.
  Future<void> _sync(Channel channel, {bool initial = false}) async {
    if (_syncing) return;
    _syncing = true;
    try {
      do {
        final snapshotNeeded = !initial || _changed;
        initial = false;
        _changed = false;
        if (snapshotNeeded) {
          final snapshot = await channel.call(Wire.syncSnapshot);
          if (_channel != channel) return;
          _apply(snapshot);
        }
        final targets = conversations;
        for (var i = 0; i < targets.length; i += 4) {
          await Future.wait(
            targets.skip(i).take(4).map((peer) async {
              final page = History.read(
                await channel.call(Wire.messageList, {'peer': peer}),
              );
              if (_channel != channel) return;
              final prior = history[peer];
              if (prior == null || page.events.isEmpty) {
                history[peer] = page;
              } else {
                final first = prior.events.indexWhere(
                  (e) => e['eventId'] == page.events.first['eventId'],
                );
                history[peer] = first > 0
                    ? page.prepend(
                        History(
                          prior.events.take(first).toList(),
                          prior.before,
                        ),
                      )
                    : page;
              }
            }),
          );
          if (_channel != channel) return;
        }
        synced = DateTime.now();
        revision++;
        _attempt = 0;
        _notify();
      } while (_changed && _channel == channel);
    } catch (e) {
      if (_channel == channel) _disconnect(_problem(e));
    } finally {
      if (_channel == channel) _syncing = false;
    }
  }

  Future<void> older(String peer) async {
    final channel = _channel;
    final current = history[peer];
    if (channel == null || current?.before == null) return;
    final page = await channel.call(Wire.messageList, {
      'peer': peer,
      'before': current!.before,
    });
    if (channel != _channel || history[peer]?.before != current.before) return;
    history[peer] = history[peer]!.prepend(History.read(page));
    _notify();
  }

  Future<Json> readCase(String caseId, int cursor) async {
    final channel = _channel;
    if (channel == null || !online) throw const LinkError('节点离线');
    final page = await channel.call(Wire.caseGet, {
      'caseId': caseId,
      'cursor': cursor,
    });
    if (channel != _channel) throw const LinkError('连接已更换，请重新加载');
    return page;
  }

  Future<void> send(
    String peer,
    String text, {
    String? capability,
    Json? reply,
  }) async {
    if (_outstanding.containsKey(peer)) throw const LinkError('请先核对上次提交的结果');
    if (text.trim().isEmpty || text.runes.length > Wire.textLimit) {
      throw const LinkError('请输入 1 至 ${Wire.textLimit} 个字符');
    }
    if (capability != null &&
        (peer.startsWith('#') || !Wire.skill.hasMatch(capability))) {
      throw const LinkError('任务需要单个联系人和有效的能力名');
    }
    final params = {
      'to': peer,
      'text': text,
      'clientRequestId': 'app-${randomToken()}',
      'capability': ?capability,
      if (reply != null) ...{
        'replyTo': reply['eventId'],
        'threadId': reply['threadId'],
        if (reply['caseId'] != null) 'caseId': reply['caseId'],
      },
    };
    await _submit(peer, params);
  }

  Future<void> retry(String peer) => _submit(peer, _outstanding[peer]!);

  void discard(String peer) {
    _outstanding.remove(peer);
    _notify();
  }

  Future<void> _submit(String peer, Json params) async {
    if (!canSend || !conversations.contains(peer)) {
      throw const LinkError('当前无法向该会话发送');
    }
    final method = params.containsKey('capability')
        ? Wire.taskCreate
        : Wire.messageSend;
    try {
      await _channel!.call(method, params);
      _outstanding.remove(peer);
      _notify();
      unawaited(refresh());
    } on LinkError catch (e) {
      if (e.retry) {
        _outstanding[peer] = params;
        _notify();
      }
      rethrow;
    }
  }

  @override
  void dispose() {
    _disposed = true;
    _retry?.cancel();
    _channel?.close();
    _channel = null;
    super.dispose();
  }
}
