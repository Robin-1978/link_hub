import 'dart:convert';
import 'dart:math';

import 'package:basic_utils/basic_utils.dart';
import 'package:crypto/crypto.dart';
import 'package:pointycastle/asn1.dart';

import 'wire.dart';

typedef Json = Map<String, dynamic>;

/// `owner` is an internal routing identity. Keep the protocol address intact
/// while presenting it as the Node itself in user-facing contact lists.
String peerLabel(String address) {
  if (address.startsWith('#')) return address;
  final parts = address.split('/');
  if (parts.length == 2 && parts[1] == 'owner') return parts[0];
  return address;
}

class LinkError implements Exception {
  final String message;
  final bool retry;
  const LinkError(this.message, {this.retry = false});
  @override
  String toString() => message;
}

String randomToken() {
  final random = Random.secure();
  return base64Url
      .encode(List.generate(32, (_) => random.nextInt(256)))
      .replaceAll('=', '');
}

String fingerprint(List<int> der) => sha256
    .convert(der)
    .bytes
    .map((byte) => byte.toRadixString(16).padLeft(2, '0'))
    .join(':');

class Endpoint {
  final String hub, node, owner, pin;
  final bool writable, admin;
  String get access => admin ? '完整 Node 管理' : (writable ? '可收发' : '只读');
  String get address => '$node/$owner';

  Endpoint(Json data)
    : hub = data['hub'],
      node = data['node'],
      owner = data['owner'],
      pin = data['fingerprint'],
      admin = data['admin'] == true,
      writable = data['writable'] {
    final uri = Uri.tryParse(hub);
    if ((data.containsKey('admin') && (!admin || !writable)) ||
        !Wire.name.hasMatch(node) ||
        !Wire.name.hasMatch(owner) ||
        !Wire.pin.hasMatch(pin) ||
        !Wire.hub.hasMatch(hub) ||
        uri == null ||
        uri.host.isEmpty ||
        uri.path != '/link' ||
        uri.userInfo.isNotEmpty ||
        uri.hasFragment ||
        uri.hasQuery ||
        uri.port > 65535 ||
        hub.contains(r'\')) {
      throw const LinkError('绑定码中的节点、指纹或中继地址无效');
    }
  }

  Json toJson() => {
    'hub': hub,
    'node': node,
    'owner': owner,
    'fingerprint': pin,
    'writable': writable,
    if (admin) 'admin': true,
  };
}

class Invitation {
  final Endpoint endpoint;
  final String ticket, code;
  final DateTime expires;
  Invitation._(Json data)
    : endpoint = Endpoint(data),
      ticket = data['ticket'],
      code = data['code'],
      expires = DateTime.fromMillisecondsSinceEpoch(
        (data['expires'] as int) * 1000,
      ) {
    if (data['protocol'] != Wire.profile ||
        !Wire.token.hasMatch(ticket) ||
        !Wire.token.hasMatch(code) ||
        data.length != (endpoint.admin ? 10 : 9)) {
      throw const LinkError('请使用节点控制台生成的个人设备绑定码');
    }
    if (!expires.isAfter(DateTime.now())) {
      throw const LinkError('绑定码已过期，请在节点上重新生成');
    }
  }

  factory Invitation.parse(String source) {
    try {
      if (source.length > 4096) throw const FormatException();
      return Invitation._(jsonDecode(source) as Json);
    } on LinkError {
      rethrow;
    } catch (_) {
      throw const LinkError('无法读取绑定码，请检查内容是否完整');
    }
  }
}

class Device {
  final Endpoint endpoint;
  final String certificate, privateKey, routeToken;
  final bool pending;

  Device(
    this.endpoint,
    this.certificate,
    this.privateKey,
    this.routeToken, {
    this.pending = true,
  });

  late final String pin = fingerprint(
    CryptoUtils.getBytesFromPEMString(certificate),
  );
  String get id => pin.replaceAll(':', '');

  Device approved() =>
      Device(endpoint, certificate, privateKey, routeToken, pending: false);

  // Only the encrypted credential store receives this object.
  String serialize() => jsonEncode({
    'endpoint': endpoint.toJson(),
    'certificate': certificate,
    'key': privateKey,
    'route': routeToken,
    'pending': pending,
  });

  factory Device.restore(String encoded) {
    final data = jsonDecode(encoded) as Json;
    return Device(
      Endpoint(data['endpoint']),
      data['certificate'],
      data['key'],
      data['route'],
      pending: data['pending'],
    );
  }
}

Device generateDevice(Endpoint endpoint) {
  final keys = CryptoUtils.generateEcKeyPair(curve: 'prime256v1');
  final key = keys.privateKey as ECPrivateKey;
  final public = CryptoUtils.encodeEcPublicKeyToPem(
    keys.publicKey as ECPublicKey,
  );
  final subject = X509Utils.encodeDN({'CN': 'Link Device'});
  final start = DateTime.now().toUtc().subtract(const Duration(minutes: 5));
  final serial = sha256
      .convert(ascii.encode(randomToken()))
      .toString()
      .substring(0, 32);

  // RFC 5758 §3.2 requires absent ECDSA parameters in BOTH identifiers.
  // basic_utils 5.8.2 generateSelfSignedCertificate adds an explicit NULL.
  final algorithm = ASN1Sequence(
    elements: [
      ASN1ObjectIdentifier.fromIdentifierString('1.2.840.10045.4.3.2'),
    ],
  );
  final tbs = ASN1Sequence(
    elements: [
      ASN1Sequence(tag: 0xa0, elements: [ASN1Integer.fromtInt(2)]),
      ASN1Integer(BigInt.parse(serial, radix: 16)),
      algorithm,
      subject,
      ASN1Sequence(
        elements: [
          ASN1UtcTime(start),
          ASN1UtcTime(start.add(const Duration(days: 365))),
        ],
      ),
      subject,
      ASN1Parser(CryptoUtils.getBytesFromPEMString(public)).nextObject(),
    ],
  );
  final signature = CryptoUtils.ecSign(
    key,
    tbs.encode(),
    algorithmName: 'SHA-256/ECDSA',
  );
  final der = ASN1Sequence(
    elements: [
      tbs,
      algorithm,
      ASN1BitString(
        stringValues: base64Decode(CryptoUtils.ecSignatureToBase64(signature)),
      ),
    ],
  ).encode();
  final body = StringUtils.chunk(base64Encode(der), 64).join('\n');
  final cert =
      '-----BEGIN CERTIFICATE-----\n$body\n-----END CERTIFICATE-----\n';
  return Device(
    endpoint,
    cert,
    CryptoUtils.encodeEcPrivateKeyToPem(key),
    randomToken(),
  );
}
