import 'dart:async';

import 'package:flutter/material.dart';

import 'identity.dart';
import 'localization.dart';
import 'markup.dart';
import 'session.dart';
import 'tts.dart';
import 'ui.dart';
import 'work.dart';

class MessageBubble extends StatelessWidget {
  const MessageBubble(
    this.event, {
    super.key,
    required this.own,
    this.showTime = true,
    this.latest = true,
    this.onReply,
    this.onCase,
    this.onTask,
    this.onAttachment,
    this.onOpenAttachment,
    this.onPreviewAttachment,
    this.downloadingAttachments,
    this.attachmentStatuses,
  });
  final Json event;
  final bool own, showTime, latest;
  final VoidCallback? onReply, onCase;
  final void Function(Json, bool)? onTask;
  final Future<void> Function(Json)? onAttachment;
  final Future<void> Function(Json)? onOpenAttachment;
  final Future<void> Function(Json)? onPreviewAttachment;
  final Set<String>? downloadingAttachments;
  final Map<String, String>? attachmentStatuses;

  String bytes(Object? value) {
    if (value is! num) return '—';
    const units = ['B', 'KB', 'MB', 'GB'];
    var amount = value.toDouble();
    var index = 0;
    while (amount >= 1024 && index < units.length - 1) {
      amount /= 1024;
      index++;
    }
    return '${amount.toStringAsFixed(index == 0 ? 0 : 1)} ${units[index]}';
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final dark = Theme.of(context).brightness == Brightness.dark;
    final work = workOf(event);
    final type = work['type'] as String;
    final task = event['task'] as Json?;
    final state = work['state'] as String;
    final attachments =
        (event['attachments'] as List?)?.cast<Json>() ?? const [];
    final failed = workFailed(event);
    final plain =
        type == 'message' && event['room'] == null && event['caseId'] == null;
    final receipt = own && (latest || event['delivery'] != 'delivered');
    final hasActions =
        onCase != null ||
        onReply != null ||
        type == 'task' ||
        attachments.isNotEmpty;
    final position = own ? Alignment.centerRight : Alignment.centerLeft;
    if (type == 'progress' && state == 'running' && onCase != null) {
      return Center(
        child: TextButton.icon(
          icon: const Icon(Icons.play_circle_outline_rounded, size: 16),
          onPressed: onCase,
          label: Text(
            tr(
              context,
              '${event["sender"]} 已接手 · 协作记录',
              '${event["sender"]} took over · Collaboration record',
            ),
          ),
        ),
      );
    }
    return Column(
      children: [
        if (showTime)
          Padding(
            padding: const EdgeInsets.only(top: 6, bottom: 14),
            child: Text(
              eventTime(event),
              style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
            ),
          ),
        Align(
          alignment: position,
          child: FractionallySizedBox(
            widthFactor: .88,
            alignment: position,
            child: Align(
              alignment: position,
              child: Container(
                margin: const EdgeInsets.only(bottom: 12),
                padding: EdgeInsets.fromLTRB(14, 11, 14, hasActions ? 4 : 11),
                decoration: BoxDecoration(
                  color: own
                      ? (dark ? scheme.primaryContainer : userSurface)
                      : (dark
                            ? scheme.surfaceContainerHighest
                            : assistantSurface),
                  borderRadius: BorderRadius.circular(18).copyWith(
                    topLeft: own ? null : const Radius.circular(5),
                    topRight: own ? const Radius.circular(5) : null,
                  ),
                  border: Border.all(
                    color: own
                        ? scheme.primary.withValues(alpha: .22)
                        : scheme.outlineVariant,
                  ),
                  boxShadow: dark
                      ? const []
                      : const [
                          BoxShadow(
                            color: Color(0x080c3540),
                            blurRadius: 7,
                            offset: Offset(0, 2),
                          ),
                        ],
                ),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    if (type != 'message' || event['room'] != null || !own)
                      Text(
                        peerLabel(event['sender']),
                        style: const TextStyle(
                          color: teal,
                          fontSize: 12,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                    if (type != 'message')
                      Padding(
                        padding: const EdgeInsets.only(top: 6),
                        child: BadgeText(
                          workTypeLabel(context, type),
                          color: failed || workWaiting(event) ? amber : teal,
                        ),
                      ),
                    if (type != 'message') const SizedBox(height: 6),
                    MarkupText(
                      event['text'] as String? ?? '',
                      dense: type != 'message',
                    ),
                    for (final attachment in attachments)
                      Padding(
                        padding: const EdgeInsets.only(top: 8),
                        child: Builder(
                          builder: (context) {
                            final id = attachment['id'] as String?;
                            final downloading =
                                id != null &&
                                downloadingAttachments?.contains(id) == true;
                            final attachmentStatus = id == null
                                ? null
                                : attachmentStatuses?[id];
                            final saved =
                                attachmentStatus?.startsWith('已保存') == true;
                            final image = (attachment['mime'] as String? ?? '')
                                .startsWith('image/');
                            final failed =
                                attachmentStatus?.startsWith('保存失败') == true;
                            return Material(
                              color: Colors.transparent,
                              child: InkWell(
                                borderRadius: BorderRadius.circular(12),
                                onTap: downloading
                                    ? null
                                    : image && onPreviewAttachment != null
                                    ? () => onPreviewAttachment!(attachment)
                                    : saved && onOpenAttachment != null
                                    ? () => onOpenAttachment!(attachment)
                                    : onAttachment == null
                                    ? null
                                    : () => onAttachment!(attachment),
                                child: Container(
                                  padding: const EdgeInsets.symmetric(
                                    horizontal: 10,
                                    vertical: 8,
                                  ),
                                  decoration: BoxDecoration(
                                    color: own
                                        ? scheme.surface.withValues(alpha: .72)
                                        : scheme.surfaceContainer,
                                    borderRadius: BorderRadius.circular(12),
                                  ),
                                  child: Row(
                                    children: [
                                      Icon(
                                        image
                                            ? Icons.image_outlined
                                            : Icons.insert_drive_file_outlined,
                                        color: teal,
                                      ),
                                      const SizedBox(width: 8),
                                      Expanded(
                                        child: Column(
                                          crossAxisAlignment:
                                              CrossAxisAlignment.start,
                                          children: [
                                            Text(
                                              attachment['name'] as String? ??
                                                  '附件',
                                              maxLines: 1,
                                              overflow: TextOverflow.ellipsis,
                                              style: const TextStyle(
                                                fontWeight: FontWeight.w600,
                                              ),
                                            ),
                                            Text(
                                              '${bytes(attachment['size'])} · ${attachment['mime'] ?? '文件'}',
                                              maxLines: 1,
                                              overflow: TextOverflow.ellipsis,
                                              style: TextStyle(
                                                fontSize: 11,
                                                color: scheme.onSurfaceVariant,
                                              ),
                                            ),
                                            if (attachmentStatus != null)
                                              Padding(
                                                padding: const EdgeInsets.only(
                                                  top: 3,
                                                ),
                                                child: Row(
                                                  children: [
                                                    Icon(
                                                      downloading
                                                          ? Icons.sync_rounded
                                                          : attachmentStatus
                                                                .startsWith(
                                                                  '已保存',
                                                                )
                                                          ? Icons
                                                                .check_circle_outline_rounded
                                                          : failed
                                                          ? Icons
                                                                .refresh_rounded
                                                          : Icons
                                                                .error_outline_rounded,
                                                      size: 14,
                                                      color: downloading
                                                          ? scheme.primary
                                                          : attachmentStatus
                                                                .startsWith(
                                                                  '已保存',
                                                                )
                                                          ? Colors.green
                                                          : scheme.error,
                                                    ),
                                                    const SizedBox(width: 4),
                                                    Expanded(
                                                      child: Text(
                                                        localizedAttachmentStatus(
                                                          context,
                                                          attachmentStatus,
                                                        ),
                                                        maxLines: 2,
                                                        overflow: TextOverflow
                                                            .ellipsis,
                                                        style: TextStyle(
                                                          fontSize: 11,
                                                          color: scheme
                                                              .onSurfaceVariant,
                                                        ),
                                                      ),
                                                    ),
                                                  ],
                                                ),
                                              ),
                                          ],
                                        ),
                                      ),
                                      if (onAttachment != null ||
                                          onOpenAttachment != null)
                                        downloading
                                            ? const SizedBox.square(
                                                dimension: 20,
                                                child:
                                                    CircularProgressIndicator(
                                                      strokeWidth: 2,
                                                    ),
                                              )
                                            : IconButton(
                                                onPressed: () =>
                                                    saved &&
                                                        onOpenAttachment != null
                                                    ? onOpenAttachment!(
                                                        attachment,
                                                      )
                                                    : onAttachment!(attachment),
                                                icon: Icon(
                                                  saved
                                                      ? Icons
                                                            .open_in_new_rounded
                                                      : Icons.download_outlined,
                                                ),
                                                tooltip: failed
                                                    ? tr(
                                                        context,
                                                        '重试保存',
                                                        'Retry save',
                                                      )
                                                    : saved
                                                    ? tr(
                                                        context,
                                                        '打开附件',
                                                        'Open attachment',
                                                      )
                                                    : tr(
                                                        context,
                                                        '保存附件',
                                                        'Save attachment',
                                                      ),
                                                visualDensity:
                                                    VisualDensity.compact,
                                              ),
                                    ],
                                  ),
                                ),
                              ),
                            );
                          },
                        ),
                      ),
                    if (!own &&
                        (event['text'] as String? ?? '').trim().isNotEmpty)
                      Align(
                        alignment: Alignment.centerRight,
                        child: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            if (type == 'result')
                              TtsButton(
                                ttsEntryId('messages', event),
                                event['text'] as String,
                                color: scheme.onSurfaceVariant,
                              ),
                            MarkdownCopyButton(
                              event['text'] as String,
                              color: scheme.onSurfaceVariant,
                            ),
                          ],
                        ),
                      ),
                    if (event['verification'] case final String evidence)
                      Container(
                        width: double.infinity,
                        padding: const EdgeInsets.all(10),
                        decoration: BoxDecoration(
                          color: Theme.of(
                            context,
                          ).colorScheme.primaryContainer.withValues(alpha: .35),
                          borderRadius: BorderRadius.circular(10),
                        ),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              tr(context, '执行方已验证', 'Verified by runner'),
                              style: Theme.of(context).textTheme.labelLarge,
                            ),
                            const SizedBox(height: 4),
                            SelectableText(evidence),
                          ],
                        ),
                      )
                    else if (type == 'task' || event['caseId'] != null)
                      Text(
                        workStateLabel(context, state),
                        style: TextStyle(color: scheme.onSurfaceVariant),
                      ),
                    if (hasActions || receipt || (!plain && own))
                      Wrap(
                        crossAxisAlignment: WrapCrossAlignment.center,
                        spacing: 8,
                        children: [
                          if (receipt || (!plain && own))
                            Padding(
                              padding: const EdgeInsets.only(top: 4),
                              child: Text(
                                deliveryLabel(context, event['delivery']),
                                style: TextStyle(
                                  fontSize: 12,
                                  color: failed
                                      ? scheme.tertiary
                                      : scheme.onSurfaceVariant,
                                ),
                              ),
                            ),
                          if (onCase != null)
                            TextButton(
                              onPressed: onCase,
                              child: const LocalizedText(
                                '协作记录',
                                english: 'Collaboration record',
                              ),
                            ),
                          if (onReply != null)
                            TextButton(
                              onPressed: onReply,
                              child: const LocalizedText(
                                '回复',
                                english: 'Reply',
                              ),
                            ),
                          if (!own &&
                              onTask != null &&
                              type == 'task' &&
                              task != null) ...[
                            if (state == 'queued')
                              TextButton(
                                onPressed: () => onTask!(task, true),
                                child: const LocalizedText(
                                  '提交结果',
                                  english: 'Submit result',
                                ),
                              ),
                            if ([
                              'queued',
                              'running',
                              'waiting_input',
                              'waiting_approval',
                            ].contains(state))
                              TextButton(
                                onPressed: () => onTask!(task, false),
                                child: const LocalizedText(
                                  '取消任务',
                                  english: 'Cancel task',
                                ),
                              ),
                          ],
                        ],
                      ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ],
    );
  }
}

class CasePage extends StatefulWidget {
  const CasePage(this.node, this.caseId, this.peer, {this.agent, super.key});
  final String? agent;
  final NodeSession node;
  final String caseId, peer;
  @override
  State<CasePage> createState() => _CasePageState();
}

class _CasePageState extends State<CasePage> {
  final events = <Json>[];
  List<Json> steps = const [];
  int stepCount = 0;
  String? selected;
  final downloadingAttachments = <String>{};
  final attachmentStatuses = <String, String>{};
  int cursor = 0, revision = -1;
  bool loading = false, finished = false;
  String? error;

  Future<void> downloadAttachment(Json attachment) async {
    final id = attachment['id'] as String?;
    if (id == null || downloadingAttachments.contains(id)) return;
    setState(() => downloadingAttachments.add(id));
    setState(() => attachmentStatuses[id] = '正在保存…');
    try {
      final location = await widget.node.downloadAttachment(
        attachment,
        onProgress: (done, total) {
          if (!mounted || total <= 0) return;
          setState(
            () => attachmentStatuses[id] = '正在保存 ${done * 100 ~/ total}%',
          );
        },
      );
      if (mounted) {
        setState(() => attachmentStatuses[id] = '已保存到 $location');
      }
    } catch (e) {
      if (mounted) setState(() => attachmentStatuses[id] = '保存失败：$e');
    } finally {
      if (mounted) setState(() => downloadingAttachments.remove(id));
    }
  }

  Future<void> openAttachment(Json attachment) async {
    try {
      await widget.node.openAttachment(attachment);
    } catch (e) {
      if (mounted) notice(context, e);
    }
  }

  Future<void> previewAttachment(Json attachment) async {
    final mime = attachment['mime'] as String? ?? '';
    if (!mime.startsWith('image/')) {
      await downloadAttachment(attachment);
      return;
    }
    final id = attachment['id'] as String?;
    if (id == null || downloadingAttachments.contains(id)) return;
    setState(() {
      downloadingAttachments.add(id);
      attachmentStatuses[id] = '正在准备预览…';
    });
    try {
      final file = await widget.node.ensureAttachmentFile(
        attachment,
        onProgress: (done, total) {
          if (!mounted || total <= 0) return;
          setState(
            () => attachmentStatuses[id] = '正在准备预览 ${done * 100 ~/ total}%',
          );
        },
      );
      if (!mounted) return;
      await showDialog<void>(
        context: context,
        builder: (context) => Dialog(
          child: SafeArea(
            child: InteractiveViewer(
              minScale: .5,
              maxScale: 4,
              child: Image.file(
                file,
                fit: BoxFit.contain,
                errorBuilder: (_, error, _) => Padding(
                  padding: const EdgeInsets.all(24),
                  child: Text(
                    tr(
                      context,
                      '无法预览图片：$error',
                      'Could not preview image: $error',
                    ),
                  ),
                ),
              ),
            ),
          ),
        ),
      );
      if (mounted) setState(() => attachmentStatuses[id] = '已准备预览');
    } catch (e) {
      if (mounted) setState(() => attachmentStatuses[id] = '保存失败：$e');
    } finally {
      if (mounted) setState(() => downloadingAttachments.remove(id));
    }
  }

  @override
  void initState() {
    super.initState();
    widget.node.addListener(changed);
    unawaited(load());
  }

  @override
  void dispose() {
    widget.node.removeListener(changed);
    super.dispose();
  }

  void changed() {
    if (!mounted) return;
    if (widget.node.online && widget.node.revision != revision && !loading) {
      unawaited(load());
    } else {
      setState(() {});
    }
  }

  Future<void> load({bool more = false}) async {
    if (loading) return;
    final node = widget.node;
    setState(() {
      revision = node.revision;
      loading = true;
      error = null;
    });
    try {
      final collected = <Json>[];
      var next = more ? cursor : 0;
      // Re-read previously visible pages so receipt-only updates are reflected.
      do {
        final page = await node.readCase(
          widget.caseId,
          next,
          agent: widget.agent,
        );
        if (!mounted) return;
        if (next == 0) {
          steps = (page['steps'] as List? ?? const []).cast<Json>();
          stepCount = page['stepCount'] as int? ?? steps.length;
          if (!steps.any((s) => s['eventId'] == selected)) selected = null;
        }
        final after = page['nextCursor'] as int;
        collected.addAll((page['events'] as List).cast<Json>());
        finished = after <= next;
        next = after;
      } while (!more && !finished && next < cursor);
      if (!more) events.clear();
      events.addAll(collected);
      cursor = next;
    } catch (e) {
      error = e is LinkError ? e.message : '无法读取协作记录';
    } finally {
      if (mounted) {
        setState(() => loading = false);
        if (node.online && node.revision != revision) unawaited(load());
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Scaffold(
      appBar: AppBar(
        title: const LocalizedText('协作记录', english: 'Collaboration record'),
        actions: [
          IconButton(
            onPressed: loading ? null : () => load(),
            tooltip: tr(context, '刷新', 'Refresh'),
            icon: const Icon(Icons.refresh),
          ),
        ],
      ),
      bottomNavigationBar: widget.agent != null
          ? null
          : SafeArea(
              child: Padding(
                padding: const EdgeInsets.fromLTRB(16, 8, 16, 12),
                child: FilledButton.icon(
                  icon: const Icon(Icons.chat_bubble_outline_rounded),
                  onPressed: () => Navigator.pop(context, <String, dynamic>{}),
                  label: Text(
                    tr(
                      context,
                      widget.node.canDraft ? '回到会话发消息' : '返回会话',
                      widget.node.canDraft
                          ? 'Return to session and reply'
                          : 'Return to session',
                    ),
                  ),
                ),
              ),
            ),
      body: SafeArea(
        child: PageList(
          children: [
            Text(
              widget.agent == null
                  ? '${widget.node.address} · ${widget.caseId}'
                  : '${widget.node.label}/${widget.agent} ↔ ${widget.peer}',
              style: TextStyle(color: scheme.onSurfaceVariant),
            ),
            if (steps.isNotEmpty)
              Card(
                clipBehavior: Clip.antiAlias,
                child: Column(
                  children: [
                    for (final step in steps.take(3))
                      ListTile(
                        dense: true,
                        selected: step['eventId'] == selected,
                        contentPadding: const EdgeInsets.symmetric(
                          horizontal: 12,
                        ),
                        leading: Icon(
                          step['incoming'] == true
                              ? Icons.south_west_rounded
                              : Icons.north_east_rounded,
                          size: 18,
                        ),
                        title: Text(
                          step['peer'],
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                        ),
                        subtitle: Text(
                          step['title'] ?? '',
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                        ),
                        trailing: Text(
                          workItemLabel(context, step),
                          style: Theme.of(context).textTheme.labelMedium,
                        ),
                        onTap: () => setState(
                          () => selected = selected == step['eventId']
                              ? null
                              : step['eventId'],
                        ),
                      ),
                    if (steps.length > 3)
                      TextButton(
                        onPressed: () async {
                          final choice = await showModalBottomSheet<String>(
                            context: context,
                            useSafeArea: true,
                            showDragHandle: true,
                            builder: (sheet) => ListView(
                              shrinkWrap: true,
                              children: [
                                for (final step in steps)
                                  ListTile(
                                    title: Text(step['peer']),
                                    subtitle: Text(step['title'] ?? ''),
                                    trailing: Text(workItemLabel(sheet, step)),
                                    onTap: () =>
                                        Navigator.pop(sheet, step['eventId']),
                                  ),
                              ],
                            ),
                          );
                          if (mounted && choice != null) {
                            setState(() => selected = choice);
                          }
                        },
                        child: Text(
                          tr(
                            context,
                            '查看协作进度（$stepCount）',
                            'View progress ($stepCount)',
                          ),
                        ),
                      ),
                    if (selected != null)
                      TextButton(
                        onPressed: () => setState(() => selected = null),
                        child: const LocalizedText(
                          '显示全部记录',
                          english: 'Show all events',
                        ),
                      ),
                  ],
                ),
              ),
            if (error case final String msg)
              Text(msg, style: const TextStyle(color: amber)),
            for (final e in events)
              if (selected == null ||
                  workTaskId(e) == selected ||
                  e['replyTo'] == selected)
                MessageBubble(
                  e,
                  own:
                      e['sender'] ==
                      (widget.agent == null
                          ? widget.node.address
                          : '${widget.node.label}/${widget.agent}'),
                  onAttachment: widget.agent != null
                      ? null
                      : downloadAttachment,
                  onOpenAttachment: widget.agent != null
                      ? null
                      : openAttachment,
                  onPreviewAttachment: widget.agent != null
                      ? null
                      : previewAttachment,
                  downloadingAttachments: downloadingAttachments,
                  attachmentStatuses: attachmentStatuses,
                  onReply:
                      widget.agent == null &&
                          widget.node.canSend &&
                          e['sender'] == widget.peer &&
                          e['room'] == null
                      ? () => Navigator.of(context).pop(e)
                      : null,
                ),
            if (loading)
              const LinearProgressIndicator()
            else if (!finished && widget.node.online)
              TextButton(
                onPressed: () => load(more: true),
                child: const LocalizedText(
                  '加载后续记录',
                  english: 'Load more records',
                ),
              )
            else if (events.isEmpty && error == null)
              const LocalizedText('暂无可见记录', english: 'No visible records'),
          ],
        ),
      ),
    );
  }
}
