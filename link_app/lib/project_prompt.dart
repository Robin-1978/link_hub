import 'package:flutter/material.dart';

import 'identity.dart';
import 'localization.dart';
import 'markup.dart';
import 'session.dart';
import 'ui.dart';

Future<void> showProjectPrompt(
  BuildContext context,
  NodeSession node,
  Json share,
  Json prompt,
) => showModalBottomSheet<void>(
  context: context,
  isScrollControlled: true,
  useSafeArea: true,
  showDragHandle: true,
  builder: (_) => _Decision(node, share, prompt),
);

class _Decision extends StatefulWidget {
  const _Decision(this.node, this.share, this.prompt);
  final NodeSession node;
  final Json share, prompt;
  @override
  State<_Decision> createState() => _DecisionState();
}

class _DecisionState extends State<_Decision> {
  final answers = <String, dynamic>{};
  bool sending = false;
  String get share => widget.share['id'];
  String get id => widget.prompt['id'];
  bool get current =>
      widget.node.canSend && widget.node.pendingPrompt(share) == id;
  List<Json> get fields => (widget.prompt['fields'] as List).cast<Json>();

  Future<void> submit(String choice) async {
    if (sending || !current) return;
    setState(() => sending = true);
    var message = '请刷新进度，确认请求是否仍在等待';
    var accepted = false;
    var failed = false;
    try {
      final reply = await widget.node.answerProject(
        share,
        id,
        choice,
        choice == 'answer' ? answers : null,
      );
      if (reply['state'] == 'accepted') {
        accepted = true;
      }
    } catch (_) {
      failed = true;
    }
    if (mounted) {
      if (accepted) {
        message = tr(context, '已提交', 'Submitted');
      } else if (failed) {
        message = tr(
          context,
          '请求已变化或连接已断开，请查看最新进度',
          'The request changed or the connection closed. Check the latest progress',
        );
      } else {
        message = tr(
          context,
          '请刷新进度，确认请求是否仍在等待',
          'Refresh the progress to check whether the request is still waiting',
        );
      }
      if (!accepted) notice(context, message);
      Navigator.of(context).pop();
    }
  }

  Widget question(String index, Json field) {
    final options = (field['options'] as List).cast<String>();
    final multi = field['multiple'] == true;
    final answer = answers[index];
    final selected = answer is List<int> ? answer : <int>[];
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const SizedBox(height: 16),
        Text(
          field['label'],
          style: const TextStyle(fontWeight: FontWeight.bold),
        ),
        for (int i = 0; i < options.length; i++)
          ListTile(
            contentPadding: EdgeInsets.zero,
            title: Text(options[i]),
            leading: Icon(
              multi
                  ? selected.contains(i)
                        ? Icons.check_box
                        : Icons.check_box_outline_blank
                  : selected.contains(i)
                  ? Icons.radio_button_checked
                  : Icons.radio_button_off,
              color: selected.contains(i) ? teal : muted,
            ),
            onTap: sending
                ? null
                : () => setState(() {
                    final next = multi ? selected.toList() : <int>[];
                    if (!next.remove(i)) next.add(i);
                    if (next.isEmpty) {
                      answers.remove(index);
                    } else {
                      answers[index] = next;
                    }
                  }),
          ),
        if (field['custom'] == true)
          TextField(
            key: ValueKey((index, selected.isNotEmpty)),
            enabled: !sending,
            minLines: 1,
            maxLines: 5,
            maxLength: 2048,
            decoration: InputDecoration(
              hintText: options.isEmpty
                  ? tr(context, '输入回答', 'Enter an answer')
                  : tr(context, '或输入其他回答', 'Or enter another answer'),
            ),
            onChanged: (text) => setState(() {
              if (text.trim().isEmpty) {
                answers.remove(index);
              } else {
                answers[index] = text.trim();
              }
            }),
          ),
      ],
    );
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: widget.node,
    builder: (context, _) {
      final scheme = Theme.of(context).colorScheme;
      final permission = widget.prompt['kind'] == 'permission';
      return SingleChildScrollView(
        padding: EdgeInsets.fromLTRB(
          22,
          0,
          22,
          MediaQuery.viewInsetsOf(context).bottom + 28,
        ),
        child: SafeArea(
          top: false,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(
                '${widget.node.label} · ${widget.share["title"]}',
                style: TextStyle(color: scheme.onSurfaceVariant),
              ),
              const SizedBox(height: 8),
              if (!current)
                Text(
                  tr(
                    context,
                    sending ? '正在提交…' : '请求已处理或连接已断开',
                    sending
                        ? 'Submitting…'
                        : 'The request was handled or the connection closed',
                  ),
                )
              else ...[
                Text(
                  permission
                      ? tr(context, '允许这次操作吗？', 'Allow this operation?')
                      : tr(context, '回答问题', 'Answer the question'),
                  style: Theme.of(context).textTheme.titleLarge,
                ),
                const SizedBox(height: 12),
                MarkupText(widget.prompt['detail'], dense: permission),
                for (int i = 0; i < fields.length; i++)
                  question('$i', fields[i]),
                const SizedBox(height: 20),
                if (permission)
                  Row(
                    children: [
                      Expanded(
                        child: OutlinedButton(
                          onPressed: sending ? null : () => submit('deny'),
                          child: const LocalizedText('拒绝', english: 'Deny'),
                        ),
                      ),
                      const SizedBox(width: 12),
                      Expanded(
                        child: FilledButton(
                          onPressed: sending ? null : () => submit('allowOnce'),
                          child: const LocalizedText(
                            '仅允许一次',
                            english: 'Allow once',
                          ),
                        ),
                      ),
                    ],
                  )
                else
                  FilledButton(
                    onPressed: sending || answers.length != fields.length
                        ? null
                        : () => submit('answer'),
                    child: const LocalizedText(
                      '提交答案',
                      english: 'Submit answer',
                    ),
                  ),
              ],
            ],
          ),
        ),
      );
    },
  );
}
