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
}
