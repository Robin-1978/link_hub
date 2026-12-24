// Driven by tests/test_app.py. Only test-local public certificates and ephemeral routes.
import 'dart:convert';
import 'dart:io';

import 'package:link_app/channel.dart';
import 'package:link_app/enrollment.dart';
import 'package:link_app/identity.dart';
import 'package:link_app/wire.dart';

Future<void> main(List<String> args) async {
  final invite = Invitation.parse(stdin.readLineSync()!);
  final trust = SecurityContext()..setTrustedCertificates(args.single);
  final device = generateDevice(invite.endpoint);
  stdout.writeln(device.pin);
  final approved = await Enrollment().request(invite, device, hubTrust: trust);
  if (!approved) throw StateError('rejected');
  final saved = Device.restore(device.approved().serialize());
  Future<Channel> attach({Endpoint? endpoint}) async {
    for (var i = 0; ; i++) {
      try {
        return await LinkChannel.open(
          endpoint ?? saved.endpoint,
          saved.routeToken,
          device: saved,
          hubTrust: trust,
        );
      } on LinkError catch (e) {
        if (!e.retry || i == 5) rethrow;
        await Future<void>.delayed(const Duration(milliseconds: 300));
      }
    }
  }

  final channel = await attach();
  final msg = {'to': 'east/bot', 'text': '检查构建', 'clientRequestId': 'req-1'};
  try {
    final snapshot = await channel.call(Wire.eventsSubscribe);
    if (snapshot['self'] != 'east/robin' || snapshot['writable'] != true) {
      throw StateError('scope');
    }
    if (snapshot["admin"] == null) throw StateError("missing admin");
    await channel.call(Wire.adminAction, {
      "operation": "local",
      "data": {"name": "robin", "other": "bot"},
    });
    final changed = channel.changes.first.timeout(const Duration(seconds: 4));
    final first = await channel.call(Wire.messageSend, msg);
    await changed;
    final again = await channel.call(Wire.messageSend, msg);
    if (first['eventId'] != again['eventId']) throw StateError('replay');
    final task = await channel.call(Wire.taskCreate, {
      ...msg,
      'capability': 'review',
      'clientRequestId': 'req-2',
    });
    final page = await channel.call(Wire.caseGet, {'caseId': task['caseId']});
    if (page['events'].single['eventId'] != task['eventId']) {
      throw StateError('case');
    }
  } finally {
    channel.close();
  }
  final reconnected = await attach();
  try {
    final threads = await reconnected.call(Wire.threadList, {
      'peer': 'east/bot',
    });
    final thread = threads['threads'].single;
    if (thread['count'] != 2) throw StateError('thread continuation');
    final history = await reconnected.call(Wire.messageList, {
      'peer': 'east/bot',
      'threadId': thread['threadId'],
    });
    stdout.writeln(
      jsonEncode(history['events'].map((v) => v['kind']).toList()),
    );
  } finally {
    reconnected.close();
  }
  final wrongPin = Endpoint({
    ...saved.endpoint.toJson(),
    'fingerprint': saved.pin,
  });
  try {
    final unexpected = await attach(endpoint: wrongPin);
    unexpected.close();
    throw StateError('wrong pin accepted');
  } on LinkError catch (e) {
    if (e.retry || !e.message.contains('证书')) rethrow;
  }
}
