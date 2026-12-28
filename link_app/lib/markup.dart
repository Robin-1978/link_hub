import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'localization.dart';
import 'ui.dart';

/// Copy the original Markdown source instead of the visually rendered text.
/// This keeps headings, tables and fenced code blocks intact on the clipboard.
class MarkdownCopyButton extends StatelessWidget {
  const MarkdownCopyButton(this.value, {super.key, this.color});
  final String value;
  final Color? color;

  @override
  Widget build(BuildContext context) {
    return IconButton(
      tooltip: tr(context, '复制结果', 'Copy result'),
      visualDensity: VisualDensity.compact,
      constraints: const BoxConstraints(minWidth: 30, minHeight: 30),
      padding: EdgeInsets.zero,
      color: color,
      onPressed: value.trim().isEmpty
          ? null
          : () async {
              await Clipboard.setData(ClipboardData(text: value));
              if (context.mounted) {
                notice(context, tr(context, '结果已复制', 'Result copied'));
              }
            },
      icon: const Icon(Icons.copy_all_rounded, size: 17),
    );
  }
}

/// A small, dependency-free Markdown reader for agent output.
/// It covers headings, lists, block quotes, tables, links, inline styles and
/// fenced code blocks. The parser intentionally keeps the original text so
/// copying code or reading a diff never changes the agent's output.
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
    final pattern = RegExp(r'(\*\*.+?\*\*|`.+?`|\*.+?\*|\[[^\]]+\]\([^\)]+\))');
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
      } else if (part.startsWith('[')) {
        final close = part.indexOf('](');
        spans.add(
          TextSpan(
            text: part.substring(1, close),
            style: TextStyle(
              color: isDark ? const Color(0xff8ad7d0) : teal,
              decoration: TextDecoration.underline,
              decorationColor: isDark ? const Color(0xff8ad7d0) : teal,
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

  List<String> _cells(String line) {
    var value = line.trim();
    if (value.startsWith('|')) value = value.substring(1);
    if (value.endsWith('|') && !value.endsWith(r'\|')) {
      value = value.substring(0, value.length - 1);
    }
    return value.split('|').map((cell) {
      return cell.replaceAll(r'\|', '|').trim();
    }).toList();
  }

  bool _tableSeparator(String line) {
    final cells = _cells(line);
    return cells.length >= 2 &&
        cells.every((cell) => RegExp(r'^:?-{3,}:?$').hasMatch(cell));
  }

  Widget _table(List<String> header, List<List<String>> rows, bool isDark) {
    final border = isDark ? const Color(0xff45616b) : const Color(0xffc6d5d5);
    final headerColor = isDark
        ? const Color(0xff284953)
        : const Color(0xffe5f1ef);
    final cells = <TableRow>[
      TableRow(
        decoration: BoxDecoration(color: headerColor),
        children: [
          for (final cell in header)
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
              child: SelectableText.rich(
                _inline(cell, isDark),
                style: TextStyle(
                  color: foreground(isDark),
                  fontWeight: FontWeight.w700,
                  fontSize: dense ? 12 : 13,
                ),
              ),
            ),
        ],
      ),
    ];
    for (final row in rows) {
      final padded = [
        ...row,
        ...List<String>.filled(header.length - row.length, ''),
      ].take(header.length);
      cells.add(
        TableRow(
          children: [
            for (final cell in padded)
              Padding(
                padding: const EdgeInsets.symmetric(
                  horizontal: 10,
                  vertical: 7,
                ),
                child: SelectableText.rich(
                  _inline(cell, isDark),
                  style: TextStyle(
                    color: foreground(isDark),
                    fontSize: dense ? 12 : 13,
                    height: 1.35,
                  ),
                ),
              ),
          ],
        ),
      );
    }
    return Container(
      width: double.infinity,
      margin: const EdgeInsets.symmetric(vertical: 4),
      decoration: BoxDecoration(
        border: Border.all(color: border),
        borderRadius: BorderRadius.circular(10),
      ),
      clipBehavior: Clip.antiAlias,
      child: SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        child: Table(
          defaultColumnWidth: const IntrinsicColumnWidth(),
          border: TableBorder.symmetric(
            inside: BorderSide(color: border, width: .7),
          ),
          children: cells,
        ),
      ),
    );
  }

  Widget _quote(String text, bool isDark) {
    final border = isDark ? const Color(0xff6ebdb4) : teal;
    return Container(
      width: double.infinity,
      margin: const EdgeInsets.symmetric(vertical: 2),
      padding: const EdgeInsets.only(left: 11),
      decoration: BoxDecoration(
        border: Border(left: BorderSide(color: border, width: 3)),
      ),
      child: SelectableText.rich(
        _inline(text.replaceFirst(RegExp(r'^\s*>\s?'), ''), isDark),
        style: TextStyle(color: foreground(isDark), height: 1.42),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final isDark = dark ?? Theme.of(context).brightness == Brightness.dark;
    final lines = value.replaceAll('\r\n', '\n').split('\n');
    final children = <Widget>[];
    final code = <String>[];
    var fenced = false;
    var language = '';
    void addCode() {
      if (code.isEmpty) return;
      children.add(
        _CodeBlock(code.join('\n'), dark: isDark, language: language),
      );
      code.clear();
      language = '';
    }

    for (var index = 0; index < lines.length; index++) {
      final line = lines[index];
      final trimmed = line.trimLeft();
      if (trimmed.startsWith('```')) {
        if (fenced) addCode();
        fenced = !fenced;
        if (fenced) language = trimmed.substring(3).trim().toLowerCase();
        continue;
      }
      if (fenced) {
        code.add(line);
        continue;
      }
      if (line.trim().isEmpty) {
        children.add(const SizedBox(height: 5));
        continue;
      }
      if (index + 1 < lines.length &&
          line.contains('|') &&
          _tableSeparator(lines[index + 1])) {
        final header = _cells(line);
        final rows = <List<String>>[];
        index++;
        while (index + 1 < lines.length &&
            lines[index + 1].contains('|') &&
            lines[index + 1].trim().isNotEmpty) {
          rows.add(_cells(lines[index + 1]));
          index++;
        }
        children.add(_table(header, rows, isDark));
        continue;
      }
      if (RegExp(r'^#{1,3}\s+').hasMatch(line)) {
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
      } else if (RegExp(r'^\s*>').hasMatch(line)) {
        children.add(_quote(line, isDark));
      } else if (RegExp(r'^\s*[-*]\s+').hasMatch(line)) {
        children.add(
          _listRow('•', line.replaceFirst(RegExp(r'^\s*[-*]\s+'), ''), isDark),
        );
      } else if (RegExp(r'^\s*\d+[.)]\s+').hasMatch(line)) {
        final marker = RegExp(r'^\s*(\d+)[.)]\s+').firstMatch(line)!.group(1)!;
        children.add(
          _listRow(
            '$marker.',
            line.replaceFirst(RegExp(r'^\s*\d+[.)]\s+'), ''),
            isDark,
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

  Widget _listRow(String marker, String text, bool isDark) => Row(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      SizedBox(
        width: marker == '•' ? 20 : 24,
        child: Text(
          marker,
          style: const TextStyle(color: teal, fontWeight: FontWeight.bold),
        ),
      ),
      Expanded(
        child: SelectableText.rich(
          _inline(text, isDark),
          style: TextStyle(color: foreground(isDark), height: 1.42),
        ),
      ),
    ],
  );
}

class _CodeBlock extends StatelessWidget {
  const _CodeBlock(this.value, {required this.dark, this.language = ''});
  final String value;
  final bool dark;
  final String language;

  TextSpan _diffText() {
    final spans = <TextSpan>[];
    final lines = value.split('\n');
    for (var i = 0; i < lines.length; i++) {
      final line = lines[i];
      final color = line.startsWith('+') && !line.startsWith('+++')
          ? const Color(0xff9be7b4)
          : line.startsWith('-') && !line.startsWith('---')
          ? const Color(0xffffa6a6)
          : line.startsWith('@@')
          ? const Color(0xff8fd7ff)
          : const Color(0xffe2f3ef);
      spans.add(
        TextSpan(
          text: line,
          style: TextStyle(color: color),
        ),
      );
      if (i + 1 < lines.length) spans.add(const TextSpan(text: '\n'));
    }
    return TextSpan(children: spans);
  }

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
        Row(
          mainAxisAlignment: MainAxisAlignment.end,
          children: [
            if (language.isNotEmpty)
              Expanded(
                child: Text(
                  language,
                  style: const TextStyle(
                    color: Color(0xff8fb8b4),
                    fontSize: 11,
                    fontFamily: 'monospace',
                  ),
                ),
              ),
            IconButton(
              tooltip: tr(context, '复制代码', 'Copy code'),
              visualDensity: VisualDensity.compact,
              color: const Color(0xffb9d8d3),
              onPressed: () async {
                await Clipboard.setData(ClipboardData(text: value));
                if (context.mounted) {
                  notice(context, tr(context, '代码已复制', 'Code copied'));
                }
              },
              icon: const Icon(Icons.copy_rounded, size: 17),
            ),
          ],
        ),
        SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          child: SelectableText.rich(
            language == 'diff' || language == 'patch'
                ? _diffText()
                : TextSpan(
                    text: value,
                    style: const TextStyle(color: Color(0xffe2f3ef)),
                  ),
            style: const TextStyle(
              color: Color(0xffe2f3ef),
              fontFamily: 'monospace',
              fontSize: 13,
              height: 1.35,
            ),
          ),
        ),
      ],
    ),
  );
}
