import 'dart:async';

import 'package:flutter/services.dart';

const _asrChannel = MethodChannel('dev.linkhub.link_app/asr');
const _asrEvents = EventChannel('dev.linkhub.link_app/asr_events');

/// Thin state bridge for Android's system SpeechRecognizer.
///
/// The recognizer owns audio capture and language-model selection. Link App
/// only receives partial and final text so the user can review it before send.
class LinkAsrController {
  StreamSubscription<dynamic>? _eventsSubscription;
  String state = 'idle';
  String text = '';
  String? error;
  int revision = 0;
  void Function()? onChanged;

  void _listen() {
    _eventsSubscription ??= _asrEvents.receiveBroadcastStream().listen(
      (event) {
        if (event is! Map) return;
        final next = event['state']?.toString() ?? 'idle';
        final value = event['text']?.toString();
        if (value != null && value.isNotEmpty) text = value;
        state = next;
        error = event['error']?.toString();
        revision++;
        onChanged?.call();
      },
      onError: (Object value) {
        state = 'error';
        error = value.toString();
        revision++;
        onChanged?.call();
      },
    );
  }

  void reset() {
    state = 'idle';
    text = '';
    error = null;
    revision++;
    onChanged?.call();
  }

  Future<void> start({String? language}) async {
    _listen();
    state = 'starting';
    text = '';
    error = null;
    revision++;
    onChanged?.call();
    await _asrChannel.invokeMethod<void>('start', {
      if (language != null && language.isNotEmpty) 'language': language,
    });
  }

  Future<void> stop() => _asrChannel.invokeMethod<void>('stop');

  Future<void> cancel() async {
    try {
      await _asrChannel.invokeMethod<void>('cancel');
    } catch (_) {
      // The Activity may already be closing when a page is disposed.
    } finally {
      reset();
    }
  }

  Future<Map<String, dynamic>> status() async {
    final value = await _asrChannel.invokeMapMethod<String, dynamic>('status');
    return value ?? const {};
  }

  Future<void> dispose() async {
    await _eventsSubscription?.cancel();
    _eventsSubscription = null;
  }
}

final linkAsr = LinkAsrController();
