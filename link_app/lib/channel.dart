import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:crypto/crypto.dart';

import 'identity.dart';
import 'wire.dart';

const _offline = LinkError('连接中断，请检查节点和中继', retry: true);
const _untrusted = LinkError('节点证书或协议不匹配，已停止连接');
const _invalid = LinkError('节点返回的报文无效');

abstract interface class Channel {
  Future<Json> call(String method, [Json params = const {}]);
  Stream<Json> get changes;
  Future<LinkError> get closed;
  void close();
}

// WebSocket.connect delegates the HTTP upgrade to openUrl. Never redirect a
// request carrying a route token, even to another path on the same host.
class _RelayClient implements HttpClient {
  final HttpClient client;
  _RelayClient(SecurityContext? trust)
    : client = HttpClient(context: trust)
        ..connectionTimeout = const Duration(seconds: 8);

  @override
  Future<HttpClientRequest> openUrl(String method, Uri url) async {
    final request = await client.openUrl(method, url);
    request.followRedirects = false;
    return request;
  }

  @override
  void close({bool force = false}) => client.close(force: force);

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class LinkChannel implements Channel {
  LinkChannel._(this._frames, this._write, this._close, [this._ws]);
  final Stream<dynamic> _frames;
  final void Function(Uint8List) _write;
  final Future<void> Function() _close;
  final WebSocket? _ws;
  Socket? _bridge;
  SecureSocket? _tls;
  final _changes = StreamController<Json>.broadcast();
  final _closed = Completer<LinkError>();
  final _calls = <String, Completer<Json>>{};
  int _serial = 0;

  @override
  Stream<Json> get changes => _changes.stream;
  @override
  Future<LinkError> get closed => _closed.future;

  static Future<LinkChannel> open(
    Endpoint endpoint,
    String token, {
    Device? device,
    SecurityContext? hubTrust,
  }) async {
    final slot = sha256.convert(ascii.encode(token));
    final uri = '${endpoint.hub}/${endpoint.node}/attach/$slot';
    final client = _RelayClient(hubTrust);
    LinkChannel? channel;
    try {
      final ws = await WebSocket.connect(
        uri,
        customClient: client,
        headers: {HttpHeaders.authorizationHeader: 'Bearer $token'},
        compression: CompressionOptions.compressionOff,
      ).timeout(const Duration(seconds: 10));
      channel = LinkChannel._(ws, ws.add, () async {
        await ws.close();
      }, ws);
      ws.pingInterval = const Duration(seconds: 25);
      await channel._secure(endpoint, device);
      return channel;
    } catch (e) {
      channel?.close();
      if (e is LinkError) rethrow;
      if (e is HandshakeException && channel == null) {
        throw const LinkError('无法验证中继证书，请核对中继地址与系统时间');
      }
      throw _offline;
    } finally {
      client.close(force: true);
    }
  }

  // A WebRTC connection is only a transport. Authenticate the exact same
  // device and pinned node again before allowing any application traffic.
  static Future<LinkChannel> direct(
    Device device,
    Stream<Uint8List> frames,
    void Function(Uint8List) write,
    Future<void> Function() close,
  ) async {
    final channel = LinkChannel._(frames, write, close);
    try {
      await channel._secure(device.endpoint, device);
      return channel;
    } catch (_) {
      channel.close();
      rethrow;
    }
  }

  // dart:io needs a Socket for TLS. The one-shot loopback pair carries only
  // encrypted TLS records. Verify the paired port before accepting any bytes.
  Future<void> _secure(Endpoint endpoint, Device? device) async {
    final context = SecurityContext()
      ..minimumTlsProtocolVersion = TlsProtocolVersion.tls1_3;
    if (device != null) {
      context.useCertificateChainBytes(utf8.encode(device.certificate));
      context.usePrivateKeyBytes(utf8.encode(device.privateKey));
    }
    final local = InternetAddress.loopbackIPv4;
    final listener = await ServerSocket.bind(local, 0);
    Socket? socket;
    try {
      final pair = await Future.wait([
        listener.first,
        Socket.connect(
          local,
          listener.port,
          timeout: const Duration(seconds: 3),
        ),
      ]).timeout(const Duration(seconds: 4));
      final bridge = _bridge = pair.first;
      socket = pair.last;
      if (bridge.remotePort != socket.port ||
          bridge.remoteAddress.address != local.address) {
        throw _untrusted;
      }
      await listener.close();
      bridge.setOption(SocketOption.tcpNoDelay, true);
      socket.setOption(SocketOption.tcpNoDelay, true);
      bridge.done.catchError((Object _) => _end(_offline));
      bridge.listen(
        _write,
        onError: (_) => _end(_offline),
        onDone: () => _close().ignore(),
        cancelOnError: true,
      );
      _frames.listen(
        (chunk) {
          if (chunk is! List<int> || chunk.length > Wire.limit) {
            _end(_invalid);
          } else if (!_closed.isCompleted) {
            bridge.add(chunk);
          }
        },
        onError: (_) => _end(_offline),
        onDone: () {
          if (_ws?.closeCode == 1008) {
            _end(const LinkError('中继拒绝连接，请核对设备授权'));
          } else if (_ws?.closeCode == 1013) {
            _end(const LinkError('节点离线、通道占用或授权已撤销', retry: true));
          } else {
            bridge.close().ignore();
          }
        },
        cancelOnError: true,
      );

      bool rejected = false;
      bool trusted(X509Certificate cert) {
        final now = DateTime.now();
        return fingerprint(cert.der) == endpoint.pin &&
            !now.isBefore(cert.startValidity) &&
            now.isBefore(cert.endValidity);
      }

      try {
        final tls = _tls = await SecureSocket.secure(
          socket,
          host: endpoint.node,
          context: context,
          supportedProtocols: [Wire.profile],
          onBadCertificate: (cert) {
            rejected = !trusted(cert);
            return !rejected;
          },
        ).timeout(const Duration(seconds: 10));
        if (_closed.isCompleted ||
            tls.selectedProtocol != Wire.profile ||
            tls.peerCertificate == null ||
            !trusted(tls.peerCertificate!)) {
          tls.destroy();
          throw _untrusted;
        }
        tls.done.catchError((Object _) => _end(_offline));
        tls.listen(
          _receive,
          onError: (_) => _end(_offline),
          onDone: () => _end(_offline),
        );
      } catch (_) {
        if (_closed.isCompleted) throw await closed;
        if (rejected) throw _untrusted;
        rethrow;
      }
    } catch (_) {
      socket?.destroy();
      rethrow;
    } finally {
      await listener.close();
    }
  }

  final _bytes = BytesBuilder(copy: false);

  void _receive(Uint8List data) {
    try {
      int start = 0;
      while (start < data.length) {
        final lf = data.indexOf(10, start);
        final end = lf == -1 ? data.length : lf;
        if (_bytes.length + end - start >= Wire.limit) throw _invalid;
        _bytes.add(Uint8List.sublistView(data, start, end));
        if (lf == -1) return;
        start = lf + 1;
        final packet = jsonDecode(utf8.decode(_bytes.takeBytes())) as Json;
        if (packet['jsonrpc'] != Wire.version) throw _invalid;
        if (packet['method'] == Wire.syncChanged && !packet.containsKey('id')) {
          final params = packet['params'];
          _changes.add(params is Json ? params : const <String, dynamic>{});
          continue;
        }
        final id = packet['id'];
        final call = _calls[id];
        if (packet.containsKey('method')) throw _invalid;
        if (call == null) {
          // IDs are monotonic for this channel. A timed-out RPC can still
          // finish. Never apply a late reply to another call.
          final sent = id is String && id.startsWith('r')
              ? int.tryParse(id.substring(1))
              : null;
          if (sent != null && sent > 0 && sent <= _serial && id == 'r$sent') {
            continue;
          }
          throw _invalid;
        }
        if (packet['error'] case final Json error) {
          call.completeError(
            LinkError(switch (error['code']) {
              Wire.busy => '节点请求过多，请稍后再试',
              Wire.readOnly => '设备只有查看权限',
              Wire.attachmentUnavailable => '附件暂不可用。请检查发送节点是否在线，文件已清理时请重新发送。',
              Wire.attachmentCapacity => '节点附件空间不足。请先清理文件或等待队列完成。',
              Wire.invalidParams => '参数或权限不符合节点要求，请检查联系人和任务能力',
              _ => '节点无法处理该请求',
            }),
          );
        } else {
          call.complete(packet['result'] as Json);
        }
        _calls.remove(id);
      }
    } catch (_) {
      _end(_invalid);
    }
  }

  @override
  Future<Json> call(String method, [Json params = const {}]) async {
    if (_closed.isCompleted) throw await closed;
    final id = 'r${++_serial}';
    final message = jsonEncode({
      'jsonrpc': Wire.version,
      'id': id,
      'method': method,
      'params': params,
    });
    final bytes = utf8.encode('$message\n');
    if (bytes.length > Wire.limit) throw const LinkError('消息过长，请分段发送');
    final reply = _calls[id] = Completer<Json>();
    try {
      _tls!.add(bytes);
      // Only startup and submission wait here. Running turns have no phone deadline.
      final timeout = switch (method) {
        Wire.deviceBind => const Duration(seconds: 310),
        Wire.developmentCreate ||
        Wire.developmentSend ||
        Wire.developmentOpen ||
        Wire.developmentRead ||
        Wire.developmentModels ||
        Wire.developmentInterrupt ||
        Wire.developmentReply => const Duration(seconds: 60),
        _ => const Duration(seconds: 15),
      };
      return await reply.future.timeout(timeout);
    } on TimeoutException {
      // A read deadline is independent of the verified WebSocket/RTC path.
      throw const LinkError('请求超时，请核对最新状态', retry: true);
    } on LinkError {
      rethrow;
    } catch (_) {
      _calls.remove(id);
      close();
      throw _offline;
    } finally {
      _calls.remove(id);
    }
  }

  @override
  void close() => _end(_offline);

  void _end(LinkError error) {
    if (_closed.isCompleted) return;
    _closed.complete(error);
    for (final pending in _calls.values) {
      if (!pending.isCompleted) pending.completeError(error);
    }
    _calls.clear();
    _changes.close();
    _tls?.destroy();
    _bridge?.destroy();
    _close().ignore();
  }
}

Future<Channel> connectDevice(Device device) =>
    LinkChannel.open(device.endpoint, device.routeToken, device: device);
