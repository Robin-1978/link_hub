import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:crypto/crypto.dart';

import 'localization.dart';
import 'ui.dart';

const _ttsChannel = MethodChannel('dev.linkhub.link_app/tts');
const _ttsEvents = EventChannel('dev.linkhub.link_app/tts_events');

String speechText(String markdown) {
  var value = markdown.replaceAll(RegExp(r'```[\s\S]*?```'), '');
  value = value.replaceAllMapped(
    RegExp(r'`([^`]+)`'),
    (match) => match.group(1)!,
  );
  value = value.replaceAll(RegExp(r'!\[[^\]]*\]\([^)]*\)'), '');
  value = value.replaceAllMapped(
    RegExp(r'\[([^\]]+)\]\([^)]*\)'),
    (match) => match.group(1)!,
  );
  value = value.replaceAllMapped(
    RegExp(r'\*\*([^*]+)\*\*'),
    (match) => match.group(1)!,
  );
  value = value.replaceAllMapped(
    RegExp(r'(?<!\*)\*([^*]+)\*(?!\*)'),
    (match) => match.group(1)!,
  );
  value = value.replaceAll(RegExp(r'^\s*#{1,6}\s+', multiLine: true), '');
  value = value.replaceAll(RegExp(r'^\s*[-*+]\s+', multiLine: true), '');
  value = value.replaceAll(RegExp(r'^\s*\d+[.)]\s+', multiLine: true), '');
  value = value.replaceAll('|', ' ');
  return value.replaceAll(RegExp(r'\s+'), ' ').trim();
}

/// Build a playback key that is independent of the current list position.
/// Native adapters provide `entryId`; the digest keeps older entries stable
/// while they are being upgraded to that field.
String ttsEntryId(String scope, Map<String, dynamic> entry) {
  for (final key in const ['entryId', 'eventId', 'id', 'clientRequestId']) {
    final value = entry[key];
    if (value != null && value.toString().trim().isNotEmpty) {
      return '$scope:${value.toString()}';
    }
  }
  final role = entry['role']?.toString() ?? '';
  final text = entry['text']?.toString() ?? '';
  final timestamp = entry['createdAt']?.toString() ?? '';
  final digest = sha256
      .convert(utf8.encode('$scope\u0000$role\u0000$timestamp\u0000$text'))
      .toString();
  return '$scope:hash:$digest';
}

class LinkTtsController extends ChangeNotifier {
  String? activeId;
  StreamSubscription<dynamic>? _eventsSubscription;

  void _listen() {
    _eventsSubscription ??= _ttsEvents.receiveBroadcastStream().listen(
      (event) {
        if (event is! Map) return;
        final state = event['state'];
        if (state == 'done' || state == 'stopped' || state == 'error') {
          activeId = null;
          notifyListeners();
        }
      },
      onError: (_) {
        activeId = null;
        notifyListeners();
      },
    );
  }

  Future<void> toggle(BuildContext context, String id, String markdown) async {
    if (activeId == id) {
      await stop();
      return;
    }
    await stop();
    final text = speechText(markdown);
    if (text.isEmpty) return;
    _listen();
    activeId = id;
    notifyListeners();
    try {
      await _ttsChannel.invokeMethod('speak', {'id': id, 'text': text});
    } on PlatformException catch (error) {
      activeId = null;
      notifyListeners();
      if (context.mounted) {
        notice(
          context,
          tr(
            context,
            '当前设备的语音引擎不可用，请先在系统设置安装语音数据。',
            'The device TTS engine is unavailable. Install voice data in system settings.',
          ),
        );
      }
      debugPrint('TTS failed: ${error.message}');
    }
  }

  Future<void> stop() async {
    if (activeId == null) return;
    activeId = null;
    notifyListeners();
    try {
      await _ttsChannel.invokeMethod('stop');
    } catch (_) {}
  }
}

final linkTts = LinkTtsController();

class TtsButton extends StatelessWidget {
  const TtsButton(this.id, this.value, {super.key, this.color});
  final String id;
  final String value;
  final Color? color;

  @override
  Widget build(BuildContext context) {
    return AnimatedBuilder(
      animation: linkTts,
      builder: (context, _) {
        final active = linkTts.activeId == id;
        return IconButton(
          tooltip: tr(
            context,
            active ? '停止朗读' : '朗读结果',
            active ? 'Stop reading' : 'Read result',
          ),
          visualDensity: VisualDensity.compact,
          constraints: const BoxConstraints(minWidth: 34, minHeight: 30),
          padding: EdgeInsets.zero,
          color: color,
          onPressed: value.trim().isEmpty
              ? null
              : () => unawaited(linkTts.toggle(context, id, value)),
          icon: Icon(
            active ? Icons.stop_circle_outlined : Icons.volume_up_outlined,
            size: 18,
          ),
        );
      },
    );
  }
}
