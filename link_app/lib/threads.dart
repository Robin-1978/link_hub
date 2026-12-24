import 'dart:async';

import 'package:flutter/material.dart';

import 'identity.dart';
import 'session.dart';
import 'ui.dart';

String shortThreadId(String id) =>
    '#${id.length > 8 ? id.substring(0, 8) : id}';

String threadTitle(List<Json> events) {
  final opening = events.where((e) => e['kind'] != 'started').firstOrNull;
  if (opening == null) return '新会话';
  return (opening['text'] as String).replaceAll(RegExp(r'\s+'), ' ').trim();
}

class ThreadPicker extends StatefulWidget {
  const ThreadPicker(this.node, this.peer, this.selected, {super.key});
  final NodeSession node;
  final String peer;
  final String? selected;

  @override
  State<ThreadPicker> createState() => _ThreadPickerState();
}

class _ThreadPickerState extends State<ThreadPicker> {
  final threads = <Json>[];
  int? before;
  bool loading = true;
  String? error;

  @override
  void initState() {
    super.initState();
    unawaited(load());
  }

  Future<void> load() async {
    setState(() {
      loading = true;
      error = null;
    });
    try {
      final page = await widget.node.listThreads(widget.peer, before: before);
      if (!mounted) return;
      threads.addAll((page['threads'] as List).cast<Json>());
      before = page['nextBefore'];
    } catch (e) {
      error = e is LinkError ? e.message : '无法读取会话';
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  @override
  Widget build(BuildContext context) => SafeArea(
    child: SizedBox(
      height: MediaQuery.sizeOf(context).height * .65,
      child: Column(
        children: [
          Text(
            '与 ${widget.peer} 的会话',
            style: Theme.of(context).textTheme.titleMedium,
          ),
          if (widget.node.canSend)
            ListTile(
              leading: const Icon(Icons.add, color: teal),
              title: const Text('新建会话', style: TextStyle(color: teal)),
              onTap: () => Navigator.pop(context, 't-${randomToken()}'),
            ),
          const Divider(height: 1),
          Expanded(
            child: ListView.builder(
              itemCount: threads.length + 1,
              itemBuilder: (context, i) {
                if (i == threads.length) {
                  if (loading) return const LinearProgressIndicator();
                  if (error != null || before != null) {
                    return TextButton(
                      onPressed: load,
                      child: Text(error ?? '更早的会话'),
                    );
                  }
                  return threads.isEmpty
                      ? const ListTile(title: Text('暂无会话记录'))
                      : const SizedBox.shrink();
                }
                final t = threads[i];
                final selected = t['threadId'] == widget.selected;
                final time = stamp(
                  DateTime.fromMillisecondsSinceEpoch(t['updatedAt'] * 1000),
                );
                return ListTile(
                  selected: selected,
                  selectedTileColor: mist,
                  title: Text(
                    t['title'],
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                  ),
                  subtitle: Text(
                    '$time · ${t['count']} 条 · ${shortThreadId(t['threadId'])}',
                  ),
                  trailing: selected
                      ? const Icon(Icons.check, color: teal)
                      : null,
                  onTap: () => Navigator.pop(context, t['threadId']),
                );
              },
            ),
          ),
        ],
      ),
    ),
  );
}
