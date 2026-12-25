import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

enum AppAppearance { system, light, dark }

extension AppAppearanceDetails on AppAppearance {
  String get label => switch (this) {
    AppAppearance.system => '跟随系统',
    AppAppearance.light => '浅色',
    AppAppearance.dark => '深色',
  };

  IconData get icon => switch (this) {
    AppAppearance.system => Icons.brightness_auto_outlined,
    AppAppearance.light => Icons.light_mode_outlined,
    AppAppearance.dark => Icons.dark_mode_outlined,
  };

  ThemeMode get themeMode => switch (this) {
    AppAppearance.system => ThemeMode.system,
    AppAppearance.light => ThemeMode.light,
    AppAppearance.dark => ThemeMode.dark,
  };
}

class AppearanceController extends ChangeNotifier {
  AppearanceController({this.storage = const FlutterSecureStorage()});
  static const key = 'link.appearance';
  final FlutterSecureStorage storage;
  AppAppearance value = AppAppearance.system;

  ThemeMode get themeMode => value.themeMode;

  Future<void> load() async {
    try {
      value = switch (await storage.read(key: key)) {
        'light' => AppAppearance.light,
        'dark' => AppAppearance.dark,
        _ => AppAppearance.system,
      };
    } catch (_) {
      value = AppAppearance.system;
    }
    notifyListeners();
  }

  Future<void> set(AppAppearance next) async {
    if (next == value) return;
    try {
      await storage.write(key: key, value: next.name);
    } catch (_) {
      throw const AppearanceError();
    }
    value = next;
    notifyListeners();
  }
}

class AppearanceError implements Exception {
  const AppearanceError();
}
