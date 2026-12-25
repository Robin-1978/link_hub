import 'dart:async';
import 'dart:typed_data';

import 'package:flutter_webrtc/flutter_webrtc.dart' as rtc;

import 'channel.dart';
import 'identity.dart';
import 'wire.dart';

Future<Channel> connectAuto(Device device) async => AutoChannel(
  await connectDevice(device),
  (relay, mode) => _connectRtc(device, relay, mode),
);

/// Keep the verified relay available while probing and as a warm fallback.
/// A call belongs to the path that accepted it. Never resend uncertain writes.
class AutoChannel implements Channel {
  AutoChannel(Channel relay, this._connect) : _relay = relay {
    _watch(relay);
  }

  final Future<Channel> Function(Channel, String) _connect;
  Channel? _relay, _peer;
  final _changes = StreamController<Json>.broadcast();
  final _closed = Completer<LinkError>();
  Timer? _retry;
  String? _mode;
  bool _probing = false;
  bool get direct => _peer != null;
  @override
  Stream<Json> get changes => _changes.stream;
  @override
  Future<LinkError> get closed => _closed.future;

  void _watch(Channel path) {
    path.changes.listen((hint) {
      if (!_closed.isCompleted && path == (_peer ?? _relay)) _changes.add(hint);
    });
    path.closed.then((error) {
      if (_closed.isCompleted) return;
      if (_peer == path) {
        _peer = null;
        if (_relay != null) {
          _changes.add(const <String, dynamic>{});
          _schedule();
        }
      } else if (_relay == path) {
        _relay = null;
      }
      if (_peer == null && _relay == null) _end(error);
    });
  }

  @override
  Future<Json> call(String method, [Json params = const {}]) async {
    final path = _peer ?? _relay;
    if (path == null) throw await closed;
    Json result;
    try {
      result = await path.call(method, params);
    } on LinkError catch (e) {
      // Only safe reads may cross over to the surviving route automatically.
      final other = path == _peer ? _relay : _peer;
      if (!e.retry ||
          other == null ||
          other == path ||
          !const {
            Wire.syncSnapshot,
            Wire.messageList,
            Wire.messageSync,
            Wire.caseGet,
            Wire.threadList,
            Wire.developmentList,
            Wire.developmentFolders,
            Wire.developmentOpen,
            Wire.developmentRead,
            Wire.developmentModels,
          }.contains(method)) {
        rethrow;
      }
      result = await other.call(method, params);
    }
    if (method == Wire.eventsSubscribe &&
        const ['cloudflare', 'host'].contains(result['p2p'])) {
      _mode = result['p2p'];
      unawaited(_probe());
    }
    return result;
  }

  void _schedule() {
    if (_closed.isCompleted || _relay == null || direct) return;
    _retry?.cancel();
    _retry = Timer(const Duration(seconds: 30), _probe);
  }

  Future<void> _probe() async {
    final relay = _relay;
    if (_probing || relay == null || direct || _mode == null) return;
    _probing = true;
    Channel? candidate;
    try {
      candidate = await _connect(relay, _mode!);
      if (_relay != relay) return;
      await candidate.call(Wire.eventsSubscribe);
      if (_relay != relay) return;
      _peer = candidate;
      _watch(candidate);
      candidate = null;
      _changes.add(const <String, dynamic>{});
    } catch (_) {
      // ICE blocked, unsupported client or rejected certificate. Never allow
      // this optional path to interrupt an already authenticated relay.
      _schedule();
    } finally {
      candidate?.close();
      _probing = false;
    }
  }

  @override
  void close() => _end(const LinkError('连接已关闭', retry: true));

  void _end(LinkError error) {
    if (_closed.isCompleted) return;
    _closed.complete(error);
    _retry?.cancel();
    _peer?.close();
    _relay?.close();
    _peer = _relay = null;
    _changes.close();
  }
}

Future<Channel> _connectRtc(Device device, Channel relay, String mode) async {
  final pc = await rtc.createPeerConnection({
    'iceServers': [
      if (mode == 'cloudflare') {'urls': 'stun:stun.cloudflare.com:3478'},
    ],
    'sdpSemantics': 'unified-plan',
    'iceCandidatePoolSize': 0,
  });
  final frames = StreamController<Uint8List>();
  final opened = Completer<void>();
  Future<void> close() async {
    if (frames.isClosed) return;
    unawaited(frames.close());
    if (!opened.isCompleted) opened.complete();
    await pc.dispose();
  }

  try {
    final gathered = Completer<void>();
    pc.onIceGatheringState = (state) {
      if (state == rtc.RTCIceGatheringState.RTCIceGatheringStateComplete &&
          !gathered.isCompleted) {
        gathered.complete();
      }
    };
    pc.onConnectionState = (state) {
      if (state == rtc.RTCPeerConnectionState.RTCPeerConnectionStateFailed ||
          state ==
              rtc.RTCPeerConnectionState.RTCPeerConnectionStateDisconnected ||
          state == rtc.RTCPeerConnectionState.RTCPeerConnectionStateClosed) {
        close().ignore();
      }
    };
    final dc = await pc.createDataChannel(
      'link',
      rtc.RTCDataChannelInit()
        ..id = 0
        ..ordered = true
        ..negotiated = true
        ..binaryType = 'binary',
    );
    dc.onDataChannelState = (state) {
      if (state == rtc.RTCDataChannelState.RTCDataChannelOpen &&
          !opened.isCompleted) {
        opened.complete();
      } else if (state == rtc.RTCDataChannelState.RTCDataChannelClosed) {
        close().ignore();
      }
    };
    dc.onMessage = (message) {
      if (frames.isClosed) return;
      if (!message.isBinary || message.binary.length > 65536) {
        close().ignore();
      } else {
        frames.add(message.binary);
      }
    };
    // The native plug-in requests audio and video by default. Link peers
    // accept exactly one data channel, with no media negotiation.
    await pc.setLocalDescription(
      await pc.createOffer({
        'mandatory': {
          'OfferToReceiveAudio': false,
          'OfferToReceiveVideo': false,
        },
        'optional': [],
      }),
    );
    // Non-trickle ICE. On networks blocking STUN, still try local candidates.
    await gathered.future.timeout(const Duration(seconds: 6), onTimeout: () {});
    final offer = (await pc.getLocalDescription())?.sdp;
    if (offer == null || offer.length > 32768) throw const LinkError('缺少直连信息');
    final answer = await relay.call(Wire.deviceOffer, {'sdp': offer});
    final sdp = answer['sdp'] as String;
    if (sdp.length > 32768 ||
        !sdp.contains('m=application ') ||
        sdp.contains('m=audio ') ||
        sdp.contains('m=video ')) {
      throw const LinkError('直连信息无效');
    }
    await pc.setRemoteDescription(rtc.RTCSessionDescription(sdp, 'answer'));
    await opened.future.timeout(const Duration(seconds: 14));
    if (frames.isClosed ||
        dc.state != rtc.RTCDataChannelState.RTCDataChannelOpen) {
      throw const LinkError('直连不可用');
    }
    void send(Uint8List bytes) {
      if (frames.isClosed || (dc.bufferedAmount ?? 0) > 512 * 1024) {
        close().ignore();
        return;
      }
      for (int offset = 0; offset < bytes.length; offset += 16384) {
        final end = (offset + 16384).clamp(0, bytes.length);
        final chunk = Uint8List.sublistView(bytes, offset, end);
        dc
            .send(rtc.RTCDataChannelMessage.fromBinary(chunk))
            .catchError((Object _) => close());
      }
    }

    return await LinkChannel.direct(device, frames.stream, send, close);
  } catch (_) {
    await close();
    rethrow;
  }
}
