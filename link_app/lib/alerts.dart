import 'dart:convert';

import 'package:crypto/crypto.dart';
import 'package:flutter/services.dart';

import 'identity.dart';

/// Only opaque references go into the tap intent. A notification never grants access.
class WorkAlerts {
  static const _channel = MethodChannel('dev.linkhub.link_app/alerts');

  static Future<bool> enable(bool english, {bool? on}) async {
    try {
      return await _channel.invokeMethod<bool>(
            on == null ? 'resume' : 'enable',
            {'en': english, 'on': ?on},
          ) ??
          false;
    } on MissingPluginException {
      return false;
    } on PlatformException {
      return false;
    }
  }

  static Future<void> post(String device, Json hint, bool english) async {
    final labels = switch (hint['kind']) {
      'permission' => ('工作会话需要确认', 'A session needs your approval'),
      'question' => ('协作中有问题需要答复', 'An Agent needs your answer'),
      'blocked' => ('工作需要核对', 'Work needs your attention'),
      'result' => ('协作已返回结果', 'A result is ready'),
      'message' => ('收到 Agent 提醒', 'An Agent sent a reminder'),
      'finished' => ('本轮工作已结束', 'A turn has ended'),
      _ => null,
    };
    if (labels == null) return;
    final target = {
      'device': device,
      for (final field in ['share', 'agent', 'peer', 'caseId', 'eventId'])
        if (hint[field] is String) field: hint[field],
    };
    try {
      await _channel.invokeMethod<void>('post', {
        'title': english ? labels.$2 : labels.$1,
        'target': jsonEncode(target),
        'key': sha256
            .convert(
              utf8.encode(
                jsonEncode([
                  device,
                  target['share'],
                  target['agent'],
                  target['caseId'] ?? target['eventId'],
                ]),
              ),
            )
            .toString(),
      });
    } on PlatformException {
      // A changed system permission must not interrupt message sync.
    }
  }

  static Future<Json?> take() async {
    try {
      final raw = await _channel.invokeMethod<String>('take');
      if (raw == null || raw.length > 2048) return null;
      final value = jsonDecode(raw);
      if (value is Json && value.values.every((v) => v is String)) return value;
    } on MissingPluginException {
      return null;
    } on FormatException {
      return null;
    } on PlatformException {
      return null;
    }
    return null;
  }
}
