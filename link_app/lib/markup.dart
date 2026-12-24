import 'package:flutter/material.dart';

import 'ui.dart';

/// A small, dependency-free Markdown reader for agent output.
/// It covers headings, lists, emphasis, inline code and fenced code blocks.
class MarkupText extends StatelessWidget {
  const MarkupText(this.value, {super.key, this.dense = false});
  final String value;
  final bool dense;

  TextSpan _inline(String text) {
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
            style: const TextStyle(fontWeight: FontWeight.w700),
          ),
        );
      } else if (part.startsWith('`')) {
        spans.add(
          TextSpan(
            text: part.substring(1, part.length - 1),
            style: const TextStyle(
              fontFamily: 'monospace',
              backgroundColor: Color(0xffe8eef2),
            ),
          ),
        );
      } else {
        spans.add(
          TextSpan(
            text: part.substring(1, part.length - 1),
            style: const TextStyle(fontStyle: FontStyle.italic),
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
    final children = <Widget>[];
    final code = <String>[];
    var fenced = false;
    void addCode() {
      if (code.isEmpty) return;
      children.add(
        Container(
          width: double.infinity,
          margin: const EdgeInsets.symmetric(vertical: 4),
          padding: const EdgeInsets.all(12),
          decoration: BoxDecoration(
            color: const Color(0xff172b3a),
            borderRadius: BorderRadius.circular(10),
          ),
          child: SelectableText(
            code.join('\n'),
            style: const TextStyle(
              color: Color(0xffe2f3ef),
              fontFamily: 'monospace',
              fontSize: 13,
              height: 1.35,
            ),
          ),
        ),
      );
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
            _inline(line.replaceFirst(RegExp(r'^#{1,3}\s+'), '')),
            style: TextStyle(
              fontWeight: FontWeight.w700,
              fontSize: dense ? 14 : 16,
              color: ink,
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
                  _inline(line.replaceFirst(RegExp(r'^\s*[-*]\s+'), '')),
                ),
              ),
            ],
          ),
        );
      } else {
        children.add(
          SelectableText.rich(
            _inline(line),
            style: TextStyle(fontSize: dense ? 13 : null, height: 1.42),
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
