import 'package:flutter/material.dart';

import 'home.dart';
import 'ui.dart';

void main() => runApp(const LinkApp());

class LinkApp extends StatelessWidget {
  const LinkApp({super.key});

  @override
  Widget build(BuildContext context) => MaterialApp(
    title: 'Link',
    debugShowCheckedModeBanner: false,
    theme: linkTheme(),
    home: const Home(),
  );
}
