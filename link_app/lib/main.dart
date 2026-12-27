import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';

import 'appearance.dart';
import 'home.dart';
import 'localization.dart';
import 'ui.dart';

void main() => runApp(const LinkApp());

class LinkApp extends StatefulWidget {
  const LinkApp({super.key});

  @override
  State<LinkApp> createState() => _LinkAppState();
}

class _LinkAppState extends State<LinkApp> {
  final appearance = AppearanceController();
  final language = LanguageController();

  @override
  void initState() {
    super.initState();
    appearance.addListener(_changed);
    language.addListener(_changed);
    appearance.load();
    language.load();
  }

  void _changed() {
    if (mounted) setState(() {});
  }

  @override
  void dispose() {
    appearance.removeListener(_changed);
    language.removeListener(_changed);
    appearance.dispose();
    language.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => MaterialApp(
    title: 'Link App',
    debugShowCheckedModeBanner: false,
    theme: linkTheme(),
    darkTheme: linkTheme(brightness: Brightness.dark),
    themeMode: appearance.themeMode,
    locale: language.locale,
    supportedLocales: const [Locale('zh'), Locale('en')],
    localizationsDelegates: const [
      GlobalMaterialLocalizations.delegate,
      GlobalWidgetsLocalizations.delegate,
      GlobalCupertinoLocalizations.delegate,
    ],
    home: LanguageScope(
      language: language.value,
      child: Home(appearance: appearance, language: language),
    ),
  );
}
