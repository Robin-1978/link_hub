import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:link_app/project_coordinator.dart';

void main() {
  test('concurrent reads share one native request', () async {
    final gate = Completer<Map<String, dynamic>>();
    var calls = 0;
    final coordinator = ProjectCoordinator((_) {
      calls++;
      return gate.future;
    });

    final first = coordinator.read('share-1');
    final second = coordinator.read('share-1');
    expect(identical(first, second), isTrue);
    expect(calls, 1);

    gate.complete({'state': 'running'});
    expect(await first, {'state': 'running'});
  });

  test(
    'an invalidation during a read retries once for a fresh snapshot',
    () async {
      final gate = Completer<Map<String, dynamic>>();
      var calls = 0;
      final coordinator = ProjectCoordinator((_) {
        calls++;
        return calls == 1 ? gate.future : Future.value({'revision': 2});
      });

      final read = coordinator.read('share-1');
      coordinator.invalidate('share-1');
      gate.complete({'revision': 1});

      expect(await read, {'revision': 2});
      expect(calls, 2);
      expect(await coordinator.read('share-1', force: false), {'revision': 2});
    },
  );

  test(
    'clearing a coordinator prevents an old read from becoming the cache',
    () async {
      final gate = Completer<Map<String, dynamic>>();
      var calls = 0;
      final coordinator = ProjectCoordinator((_) {
        calls++;
        return calls == 1 ? gate.future : Future.value({'revision': 2});
      });

      final read = coordinator.read('share-1');
      coordinator.clear();
      gate.complete({'revision': 1});

      expect(await read, {'revision': 2});
      expect(await coordinator.read('share-1', force: false), {'revision': 2});
    },
  );

  test('hard read supersedes an older in-flight read', () async {
    final oldGate = Completer<Map<String, dynamic>>();
    var calls = 0;
    final coordinator = ProjectCoordinator((_) {
      calls++;
      return calls == 1 ? oldGate.future : Future.value({'revision': 2});
    });

    final old = coordinator.read('share-1');
    final fresh = coordinator.read('share-1', hard: true);
    expect(await fresh, {'revision': 2});
    oldGate.complete({'revision': 1});
    expect(await old, {'revision': 2});
    expect(await coordinator.read('share-1', force: false), {'revision': 2});
  });
}
