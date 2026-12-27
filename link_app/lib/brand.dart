import 'dart:math' as math;

import 'package:flutter/material.dart';

/// The Link mark shared by the Android app, node console and product assets.
///
/// It is drawn locally so the app does not need an image package or a network
/// request before the first frame. Keep the geometry in sync with
/// `docs/assets/link-mark.svg` when the identity changes.
class BrandMark extends StatelessWidget {
  const BrandMark({super.key, this.size = 36});

  final double size;

  @override
  Widget build(BuildContext context) => SizedBox.square(
    dimension: size,
    child: CustomPaint(painter: const _BrandMarkPainter()),
  );
}

class _BrandMarkPainter extends CustomPainter {
  const _BrandMarkPainter();

  static const mint = Color(0xff20c9a5);
  static const aqua = Color(0xff68e0c1);
  static const blue = Color(0xff29b6f6);
  static const ice = Color(0xffa4e9ff);

  @override
  void paint(Canvas canvas, Size size) {
    final scale = size.shortestSide / 160;
    final center = Offset(size.width / 2, size.height / 2);
    final bounds = Rect.fromLTWH(0, 0, size.width, size.height);
    final plate = Paint()
      ..shader = const LinearGradient(
        colors: [Color(0xff123f5b), Color(0xff0b3954)],
        begin: Alignment.topLeft,
        end: Alignment.bottomRight,
      ).createShader(bounds);
    canvas.drawCircle(center, 72 * scale, plate);
    final edge = Paint()
      ..color = mint.withValues(alpha: .35)
      ..style = PaintingStyle.stroke
      ..strokeWidth = 3 * scale;
    canvas.drawCircle(center, 72 * scale, edge);

    final first = Paint()
      ..shader = const LinearGradient(
        colors: [mint, aqua],
        begin: Alignment.bottomLeft,
        end: Alignment.topRight,
      ).createShader(bounds)
      ..style = PaintingStyle.stroke
      ..strokeWidth = 12.32 * scale
      ..strokeCap = StrokeCap.round
      ..strokeJoin = StrokeJoin.round;
    final second = Paint()
      ..shader = const LinearGradient(
        colors: [blue, ice],
        begin: Alignment.bottomLeft,
        end: Alignment.topRight,
      ).createShader(bounds)
      ..style = PaintingStyle.stroke
      ..strokeWidth = 12.32 * scale
      ..strokeCap = StrokeCap.round
      ..strokeJoin = StrokeJoin.round;
    // Leave a little more breathing room between the links and the plate.
    final path = Path()
      ..moveTo(50.08 * scale, 51.84 * scale)
      ..lineTo(50.08 * scale, 97.6 * scale)
      ..lineTo(96.72 * scale, 97.6 * scale);
    final angle = 35 * math.pi / 180;
    canvas.save();
    canvas.translate(center.dx, center.dy);
    canvas.rotate(-angle);
    canvas.translate(-center.dx, -center.dy);
    canvas.drawPath(path, first);
    canvas.restore();
    canvas.save();
    canvas.translate(center.dx, center.dy);
    canvas.rotate(math.pi - angle);
    canvas.translate(-center.dx, -center.dy);
    canvas.drawPath(path, second);
    canvas.restore();
  }

  @override
  bool shouldRepaint(covariant CustomPainter oldDelegate) => false;
}
