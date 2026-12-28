import 'package:flutter_test/flutter_test.dart';
import 'package:link_app/tts.dart';

void main() {
  test('speech text keeps prose and removes Markdown noise', () {
    expect(
      speechText('''# 结果

已完成 **部署**。

```diff
+ hidden code
```

- 下一步请检查 [日志](https://example.com)
'''),
      '结果 已完成 部署。 下一步请检查 日志',
    );
  });

  test('speech text returns empty for code-only output', () {
    expect(speechText('```python\nprint("ok")\n```'), isEmpty);
  });

  test('playback key does not depend on the message list position', () {
    final entry = <String, dynamic>{'role': 'assistant', 'text': '完成部署'};
    expect(ttsEntryId('share-1', entry), ttsEntryId('share-1', entry));
    expect(ttsEntryId('share-1', entry), isNot(ttsEntryId('share-2', entry)));
  });

  test('native entry id takes precedence over visible text', () {
    final first = <String, dynamic>{
      'entryId': 'codex:stable',
      'role': 'assistant',
      'text': '旧内容',
    };
    final updated = <String, dynamic>{
      'entryId': 'codex:stable',
      'role': 'assistant',
      'text': '新内容',
    };
    expect(ttsEntryId('share-1', first), ttsEntryId('share-1', updated));
  });
}
