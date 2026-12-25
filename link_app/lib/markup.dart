import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'ui.dart';

/// A small, dependency-free Markdown reader for agent output.
/// It covers headings, lists, emphasis, inline code and fenced code blocks.
class MarkupText extends StatelessWidget {
  const MarkupText(this.value, {super.key, this.dense = false, this.dark});
  final String value;
  final bool dense;
  final bool? dark;

  Color foreground(bool isDark) => isDark ? const Color(0xffe9f4f2) : ink;
  Color inlineBackground(bool isDark) =>
      isDark ? const Color(0xff2b4651) : const Color(0xffe7eff0);

  TextSpan _inline(String text, bool isDark) {
    final spans = <TextSpan>[];
    final pattern = RegExp(r'(\*\*.+?\*\*|`.+?`|\*.+?\*)');
    var end = 0;
    for (final match in pattern.allMatches(text)) {
      if (match.start > end) {
        spans.add(TextSpan(text: text.substring(end, match.start)));
      }
      final part = match.group(0)!;
      if (part.startsWith('**')) {
        spans.add(
          TextSpan(
            text: part.substring(2, part.length - 2),
            style: TextStyle(
              fontWeight: FontWeight.w700,
              color: foreground(isDark),
            ),
          ),
        );
      } else if (part.startsWith('`')) {
        spans.add(
          TextSpan(
            text: part.substring(1, part.length - 1),
            style: TextStyle(
              fontFamily: 'monospace',
              backgroundColor: inlineBackground(isDark),
              color: foreground(isDark),
            ),
          ),
        );
      } else {
        spans.add(
          TextSpan(
            text: part.substring(1, part.length - 1),
            style: TextStyle(
              fontStyle: FontStyle.italic,
              color: foreground(isDark),
            ),
          ),
        );
      }
      end = match.end;
    }
    if (end < text.length) spans.add(TextSpan(text: text.substring(end)));
    return TextSpan(children: spans);
  }

  @override
  Widget build(BuildContext context) {
    final isDark = dark ?? Theme.of(context).brightness == Brightness.dark;
    final children = <Widget>[];
    final code = <String>[];
    var fenced = false;
    void addCode() {
      if (code.isEmpty) return;
      children.add(_CodeBlock(code.join('\n'), dark: isDark));
      code.clear();
    }

    for (final line in value.replaceAll('\r\n', '\n').split('\n')) {
      if (line.trimLeft().startsWith('```')) {
        if (fenced) addCode();
        fenced = !fenced;
        continue;
      }
      if (fenced) {
        code.add(line);
      } else if (line.trim().isEmpty) {
        children.add(const SizedBox(height: 5));
      } else if (RegExp(r'^#{1,3}\s+').hasMatch(line)) {
        children.add(
          SelectableText.rich(
            _inline(line.replaceFirst(RegExp(r'^#{1,3}\s+'), ''), isDark),
            style: TextStyle(
              fontWeight: FontWeight.w700,
              fontSize: dense ? 14 : 16,
              color: foreground(isDark),
            ),
          ),
        );
      } else if (RegExp(r'^\s*[-*]\s+').hasMatch(line)) {
        children.add(
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text(
                '•  ',
                style: TextStyle(color: teal, fontWeight: FontWeight.bold),
              ),
              Expanded(
                child: SelectableText.rich(
                  _inline(
                    line.replaceFirst(RegExp(r'^\s*[-*]\s+'), ''),
                    isDark,
                  ),
                  style: TextStyle(color: foreground(isDark), height: 1.42),
                ),
              ),
            ],
          ),
        );
      } else {
        children.add(
          SelectableText.rich(
            _inline(line, isDark),
            style: TextStyle(
              color: foreground(isDark),
              fontSize: dense ? 13 : null,
              height: 1.42,
            ),
          ),
        );
      }
    }
    if (fenced) addCode();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: children,
    );
  }
}

class _CodeBlock extends StatelessWidget {
  const _CodeBlock(this.value, {required this.dark});
  final String value;
  final bool dark;

  @override
  Widget build(BuildContext context) => Container(
    width: double.infinity,
    margin: const EdgeInsets.symmetric(vertical: 4),
    padding: const EdgeInsets.fromLTRB(12, 4, 6, 12),
    decoration: BoxDecoration(
      color: dark ? const Color(0xff132c36) : const Color(0xff193743),
      borderRadius: BorderRadius.circular(10),
    ),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Align(
          alignment: Alignment.centerRight,
          child: IconButton(
            tooltip: '复制代码',
            visualDensity: VisualDensity.compact,
            color: const Color(0xffb9d8d3),
            onPressed: () async {
              await Clipboard.setData(ClipboardData(text: value));
              if (context.mounted) notice(context, '代码已复制');
            },
            icon: const Icon(Icons.copy_rounded, size: 17),
          ),
        ),
        SelectableText(
          value,
          style: const TextStyle(
            color: Color(0xffe2f3ef),
            fontFamily: 'monospace',
            fontSize: 13,
            height: 1.35,
          ),
        ),
      ],
    ),
  );
}
