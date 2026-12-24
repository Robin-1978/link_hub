import 'dart:io';

import 'channel.dart';
import 'identity.dart';
import 'wire.dart';

class Enrollment {
  Channel? _channel;
  bool _canceled = false;

  Future<bool> request(
    Invitation invite,
    Device device, {
    SecurityContext? hubTrust,
  }) async {
    if (_canceled || !invite.expires.isAfter(DateTime.now())) {
      throw const LinkError('申请已取消或过期');
    }
    final channel = _channel = await LinkChannel.open(
      invite.endpoint,
      invite.ticket,
      hubTrust: hubTrust,
    );
    try {
      if (_canceled) throw const LinkError('已取消绑定');
      final result = await channel.call(Wire.deviceBind, {
        'code': invite.code,
        'routeToken': device.routeToken,
        'certificate': device.certificate,
      });
      if (result['id'] != device.id || result['approved'] is! bool) {
        throw const LinkError('绑定回执与本机证书不匹配');
      }
      return result['approved'];
    } finally {
      channel.close();
    }
  }

  void cancel() {
    _canceled = true;
    _channel?.close();
  }
}
