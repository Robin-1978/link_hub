import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'localization.dart';
import 'work_controller.dart';

/// One compact entry point. Only the native client's count means queued work.
class WorkQueue extends StatelessWidget {
  const WorkQueue(this.work, {super.key});
  final WorkController work;

  @override
  Widget build(BuildContext context) {
    final review = work.unconfirmed.length;
    final count = work.queued;
    final sending = work.pending.where((item) => item['delivery'] == 'sending');
    final steers = work.steerPending;
    final preview =
        sending.lastOrNull?['text'] ??
        (steers > 0 ? work.steerPreview : work.queue.lastOrNull?['text']) ??
        work.unconfirmed.lastOrNull?['text'];
    final title = [
      if (review > 0) tr(context, '待核对 $review 条', 'Review $review'),
      if (steers > 0) tr(context, '插入 $steers 条', 'Steer · $steers'),
      if (count > 0)
        tr(
          context,
          steers > 0 ? '排队 $count 条' : '等待队列 · $count 条',
          'Queue · $count',
        ),
      if (sending.isNotEmpty) tr(context, '发送中', 'Sending'),
      if (preview is String && preview.isNotEmpty) preview,
    ];
    if (title.isEmpty) return const SizedBox.shrink();
    final color = Theme.of(context).colorScheme.primary;
    return InkWell(
      onTap: () => showModalBottomSheet<void>(
        context: context,
        showDragHandle: true,
        builder: (sheet) => SafeArea(
          child: ListenableBuilder(
            listenable: work,
            builder: (context, _) => _details(context),
          ),
        ),
      ),
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 6),
        child: Row(
          children: [
            Icon(
              review > 0 ? Icons.help_outline : Icons.queue_rounded,
              size: 16,
              color: color,
            ),
            const SizedBox(width: 5),
            Expanded(
              child: Text(
                title.join(' · '),
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: TextStyle(fontSize: 12, color: color),
              ),
            ),
            Icon(Icons.expand_less, size: 16, color: color),
          ],
        ),
      ),
    );
  }

  Widget _details(BuildContext context) {
    final count = work.queued;
    final pending = work.pending.where((item) => item['delivery'] == 'sending');
    return ListView(
      shrinkWrap: true,
      padding: const EdgeInsets.fromLTRB(20, 0, 20, 24),
      children: [
        if (work.unconfirmed.isNotEmpty) ...[
          Text(
            tr(context, '送达待核对', 'Delivery unconfirmed'),
            style: Theme.of(context).textTheme.titleMedium,
          ),
          Text(
            tr(
              context,
              '请先核对会话。清除只移除手机提示，不会撤回或重发指令。',
              'Check the session first. Dismissing a notice never cancels or resends an instruction.',
            ),
          ),
          for (final item in work.unconfirmed)
            ListTile(
              contentPadding: EdgeInsets.zero,
              title: SelectableText(item['text']),
              trailing: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  IconButton(
                    tooltip: tr(context, '复制指令', 'Copy instruction'),
                    icon: const Icon(Icons.copy_rounded),
                    onPressed: () =>
                        Clipboard.setData(ClipboardData(text: item['text'])),
                  ),
                  IconButton(
                    tooltip: tr(context, '仅清除此提示', 'Dismiss this notice'),
                    icon: const Icon(Icons.close_rounded),
                    onPressed: () => work.dismissUnconfirmed(item),
                  ),
                ],
              ),
            ),
        ],
        for (final item in pending)
          ListTile(
            title: Text(tr(context, '发送中', 'Sending')),
            subtitle: SelectableText(item['text']),
          ),
        if (work.steerPending > 0) ...[
          Text(
            tr(
              context,
              '插入当前回合 · ${work.steerPending} 条',
              'Steer current turn · ${work.steerPending}',
            ),
            style: Theme.of(context).textTheme.titleMedium,
          ),
          if (work.steerPreview case final String text)
            ListTile(
              contentPadding: EdgeInsets.zero,
              title: SelectableText(text),
              subtitle: Text(tr(context, '最近一条', 'Latest input')),
            ),
        ],
        if (count > 0) ...[
          Text(
            tr(context, '等待队列 · $count 条', 'Queue · $count'),
            style: Theme.of(context).textTheme.titleMedium,
          ),
          for (final (i, item) in work.queue.indexed)
            ListTile(
              leading: Text('${count - work.queue.length + i + 1}'),
              title: SelectableText(item['text']),
            ),
          if (count > work.queue.length)
            Text(
              tr(
                context,
                '另有 ${count - work.queue.length} 条未返回预览',
                '${count - work.queue.length} more without previews',
              ),
            ),
        ] else if (work.steerPending == 0 &&
            work.unconfirmed.isEmpty &&
            pending.isEmpty)
          Text(tr(context, '当前没有等待指令', 'No pending instructions')),
      ],
    );
  }
}
