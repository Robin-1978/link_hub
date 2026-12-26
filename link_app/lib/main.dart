import 'package:flutter/material.dart';

import 'appearance.dart';
import 'home.dart';
import 'ui.dart';

void main() => runApp(const LinkApp());

class LinkApp extends StatefulWidget {
  const LinkApp({super.key});

  @override
  State<LinkApp> createState() => _LinkAppState();
}

class _LinkAppState extends State<LinkApp> {
  final appearance = AppearanceController();

  @override
  void initState() {
    super.initState();
    appearance.addListener(_changed);
    appearance.load();
  }

  void _changed() {
    if (mounted) setState(() {});
  }

  @override
  void dispose() {
    appearance.removeListener(_changed);
    appearance.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => MaterialApp(
    title: 'Link App',
    debugShowCheckedModeBanner: false,
    theme: linkTheme(),
    darkTheme: linkTheme(brightness: Brightness.dark),
    themeMode: appearance.themeMode,
    home: Home(appearance: appearance),
  );
}
