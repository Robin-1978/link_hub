import 'dart:async';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/services.dart';

import 'identity.dart';
import 'asr.dart';
import 'localization.dart';
import 'markup.dart';
import 'project_prompt.dart';
import 'session.dart';
import 'tts.dart';
import 'ui.dart';
import 'wire.dart';
import 'work_controller.dart';
import 'work_queue.dart';

String agentName(String name) => switch (name) {
  'codex' => 'Codex',
  'opencode' => 'OpenCode',
  'claude' => 'Claude Code',
  'pi' => 'Pi',
  'cursor' => 'Cursor Agent',
  'grok-build' => 'Grok Build',
  _ => name,
};

String sessionTitle(Json share) => [
  share['project'],
  share['title'],
].whereType<String>().where((s) => s.isNotEmpty).toSet().join(' / ');

class DevelopmentPage extends StatefulWidget {
  const DevelopmentPage(this.node, this.share, {super.key});
  final NodeSession node;
  final Json share;

  @override
  State<DevelopmentPage> createState() => _DevelopmentState();
}

class _DevelopmentState extends State<DevelopmentPage>
    with WidgetsBindingObserver {
  final draft = TextEditingController();
  NodeSession get node => widget.node;
  String get share => widget.share['id'];
  bool get visible => node.projects.any((s) => s['id'] == share);
  // Keep a cached grant usable while the admin snapshot is being rebuilt.
  // The Node still performs the authoritative grant check on every request.
  bool get known => visible || node.cachedDevelopment(share) != null;
  String get agent => agentName(widget.share["provider"]);
  late final WorkController work;
  List<Json> modelChoices = [];
  String? selectedModel;
  String? selectedEffort;
  String? currentModel;
  String? currentEffort;
  List<String> sessionEfforts = const [];
  bool loadingModels = false;
  bool voiceMode = false;
  bool voiceRecording = false;
  int _asrRevision = -1;
  final expandedTools = <String>{};

  String get state => work.state;
  int get queued => work.queued;
  String? get unavailableReason => work.unavailableReason;
  List<Json> get entries => work.entries;
  List<Json> get liveEntries => work.liveEntries;
  List<Json> get pendingAttachments => work.pendingAttachments;
  Json? get prompt => work.prompt;
  bool get sending => work.sending;
  bool get manualRefreshing => work.manualRefreshing;
  bool get interrupting => work.interrupting;
  bool get attaching => work.attaching;
  double? get attachmentProgress => work.attachmentProgress;
  String? get receipt {
    return switch (work.receipt) {
      WorkReceipt.submitted => tr(
        context,
        '已提交到原生会话',
        'Submitted to the native session.',
      ),
      WorkReceipt.steered => tr(
        context,
        '已插入当前工作，将在下一个工具步骤后处理',
        'Added to the current run. It will be processed after the next tool step.',
      ),
      WorkReceipt.stoppedContinued => tr(
        context,
        '已跳过当前运行，继续执行下一条指令',
        'Skipped the current run. Continuing with the next instruction.',
      ),
      WorkReceipt.stopped => tr(
        context,
        '当前运行已停止，已产生的修改保留',
        'Current run stopped. Existing changes were kept.',
      ),
      WorkReceipt.idle => tr(
        context,
        '当前没有正在运行的指令',
        'No instruction is running.',
      ),
      null => null,
    };
  }

  ButtonStyle actionButtonStyle(ColorScheme scheme) => IconButton.styleFrom(
    foregroundColor: scheme.primary,
    backgroundColor: scheme.surfaceContainerHighest,
    disabledForegroundColor: scheme.onSurfaceVariant.withValues(alpha: .45),
    disabledBackgroundColor: scheme.surfaceContainerHighest.withValues(
      alpha: .65,
    ),
    side: BorderSide(color: scheme.primary.withValues(alpha: .42)),
    minimumSize: const Size(36, 36),
    padding: const EdgeInsets.all(6),
    tapTargetSize: MaterialTapTargetSize.shrinkWrap,
    visualDensity: VisualDensity.compact,
    shape: const CircleBorder(),
  );

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    work = WorkController(
      node,
      share,
      widget.share['provider'] as String? ?? '',
    );
    work.addListener(_workChanged);
    linkAsr.onChanged = _asrChanged;
    draft.addListener(_draftChanged);
    unawaited(work.start());
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    draft.removeListener(_draftChanged);
    if (linkAsr.onChanged == _asrChanged) linkAsr.onChanged = null;
    unawaited(linkAsr.cancel());
    work.dispose();
    draft.dispose();
    super.dispose();
  }

  void _draftChanged() {
    if (mounted) setState(() {});
  }

  void _workChanged() {
    if (mounted) setState(() {});
  }

  void _asrChanged() {
    if (!mounted || _asrRevision == linkAsr.revision) return;
    _asrRevision = linkAsr.revision;
    if (voiceMode && linkAsr.text.isNotEmpty) {
      draft.value = TextEditingValue(
        text: linkAsr.text,
        selection: TextSelection.collapsed(offset: linkAsr.text.length),
      );
    }
    if (linkAsr.state == 'result') {
      voiceMode = false;
      voiceRecording = false;
    } else if (linkAsr.state == 'error') {
      voiceMode = false;
      voiceRecording = false;
      final error = linkAsr.error;
      if (error != null && error.isNotEmpty) {
        notice(context, error);
      }
    }
    setState(() {});
  }

  void enterVoiceMode() {
    if (!node.canSend || attaching || !known || draft.text.trim().isNotEmpty) {
      return;
    }
    linkAsr.reset();
    setState(() {
      voiceMode = true;
      voiceRecording = false;
    });
  }

  Future<void> startVoiceRecording() async {
    if (!voiceMode || voiceRecording) return;
    setState(() => voiceRecording = true);
    try {
      final language = Localizations.localeOf(context).languageCode == 'zh'
          ? 'zh-CN'
          : 'en-US';
      await linkAsr.start(language: language);
    } on PlatformException catch (error) {
      if (!mounted) return;
      setState(() {
        voiceMode = false;
        voiceRecording = false;
      });
      final message = error.code == 'permission'
          ? tr(
              context,
              '需要麦克风权限才能听写。',
              'Microphone permission is required for dictation.',
            )
          : tr(
              context,
              '系统语音识别不可用。',
              'System speech recognition is unavailable.',
            );
      notice(context, message);
    }
  }

  void stopVoiceRecording() {
    if (!voiceRecording) return;
    setState(() => voiceRecording = false);
    unawaited(linkAsr.stop());
  }

  void cancelVoiceMode() {
    unawaited(linkAsr.cancel());
    draft.clear();
    setState(() {
      voiceMode = false;
      voiceRecording = false;
    });
  }

  Widget voiceRecorder(ColorScheme scheme) {
    final recording = voiceRecording;
    return Expanded(
      child: Listener(
        onPointerDown: (_) => unawaited(startVoiceRecording()),
        onPointerUp: (_) => stopVoiceRecording(),
        onPointerCancel: (_) => stopVoiceRecording(),
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 160),
          height: 44,
          decoration: BoxDecoration(
            color: recording ? scheme.primary : scheme.surfaceContainerHighest,
            borderRadius: BorderRadius.circular(22),
            border: Border.all(
              color: recording ? scheme.primary : scheme.outlineVariant,
            ),
          ),
          child: Row(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Icon(
                recording ? Icons.mic_rounded : Icons.mic_none_rounded,
                size: 20,
                color: recording ? scheme.onPrimary : scheme.primary,
              ),
              const SizedBox(width: 8),
              Text(
                recording
                    ? tr(context, '正在识别，松开结束', 'Listening, release to finish')
                    : tr(context, '按住说话', 'Hold to speak'),
                style: TextStyle(
                  color: recording ? scheme.onPrimary : scheme.onSurface,
                  fontWeight: FontWeight.w600,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState value) {
    work.setForeground(value == AppLifecycleState.resumed);
  }

  void exitToWorkbench() {
    if (sending || interrupting) {
      notice(
        context,
        tr(
          context,
          '当前操作正在提交，请稍候',
          'This action is being submitted. Please wait.',
        ),
      );
      return;
    }
    Navigator.of(context).popUntil((route) => route.isFirst);
  }

  Future<void> refresh({bool force = false}) => work.refresh(force: force);

  // The reading view is bound to the chosen response. New turns cannot
  // change the text while it is being selected, copied or spoken.
  void readResult(Json row) {
    final text = row['text'] as String;
    final id = ttsEntryId(share, row);
    Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (context) => Scaffold(
          appBar: AppBar(
            title: Text(
              sessionTitle(widget.share),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(fontSize: 16),
            ),
            actions: [TtsButton(id, text), MarkdownCopyButton(text)],
          ),
          body: SafeArea(
            child: Align(
              alignment: Alignment.topCenter,
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 760),
                child: SingleChildScrollView(
                  padding: const EdgeInsets.fromLTRB(18, 12, 18, 36),
                  child: SelectionArea(child: MarkupText(text)),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }

  Future<void> recoverSession() async {
    final confirm = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(tr(context, '重新同步本会话？', 'Resync this session?')),
        content: Text(
          tr(
            context,
            '用电脑返回的最新记录重建这一页。较早的手机缓存可能减少。保留草稿和待核对指令，不会停止、重发或删除电脑记录。',
            'Rebuild this view from the latest records on your computer. Older cached rows may drop out. Drafts and unconfirmed instructions stay. Nothing is stopped, resent or deleted on the computer.',
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: Text(tr(context, '取消', 'Cancel')),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: Text(tr(context, '重新同步', 'Resync')),
          ),
        ],
      ),
    );
    if (confirm != true || !mounted || sending || interrupting) return;
    final restored = await work.refresh(force: true, replace: true);
    if (!mounted) return;
    notice(
      context,
      restored
          ? tr(context, '已从电脑重新同步本会话', 'Session reloaded from your computer')
          : tr(
              context,
              '未取得可用记录，已保留原缓存',
              'No records available. The previous cache was kept.',
            ),
    );
  }

  Future<void> submit() async {
    if (!work.canSubmit) return;
    final text = draft.text.trim();
    if (text.isEmpty) return;
    if (widget.share['historyOnly'] == true) {
      final ok = await showDialog<bool>(
        context: context,
        builder: (context) => AlertDialog(
          title: Text(tr(context, '用新上下文发送？', 'Send in a new context?')),
          content: Text(
            tr(
              context,
              '这个客户端无法恢复上次的模型上下文。历史记录仍可查看，请在指令中写明必要背景。',
              'This client cannot resume its model context. History stays visible. Include any relevant details in this instruction.',
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context, false),
              child: Text(tr(context, '返回', 'Back')),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(context, true),
              child: Text(tr(context, '发送', 'Send')),
            ),
          ],
        ),
      );
      if (!mounted ||
          ok != true ||
          !work.canSubmit ||
          text != draft.text.trim()) {
        return;
      }
    }
    final attachments = List<Json>.from(work.pendingAttachments);
    draft.clear();
    try {
      await work.submit(
        text,
        model: selectedModel,
        effort: selectedEffort,
        attachments: attachments,
      );
    } catch (error) {
      if (!mounted) return;
      draft.text = draft.text.isEmpty ? text : '$text\n${draft.text}';
      notice(context, error);
    }
  }

  Future<void> pickAttachments() async {
    if (work.attaching || !work.known || !node.canSend) return;
    final picked = await FilePicker.pickFiles(type: FileType.any);
    if (!mounted || picked.isEmpty) return;
    final files = <File>[];
    final sizes = <int>[];
    for (final file in picked) {
      if (file.path == null) {
        if (mounted) notice(context, const LinkError('无法读取所选文件'));
        return;
      }
      files.add(File(file.path!));
      sizes.add(await file.length() ?? 0);
    }
    try {
      await work.addAttachments(files, sizes);
    } catch (error) {
      if (mounted) notice(context, error);
    }
  }

  Future<void> interrupt() async {
    if (work.interrupting || !work.known || !node.canSend) return;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: LocalizedText(
          queued > 0 ? '跳过当前运行并执行队列？' : '停止当前运行？',
          english: queued > 0
              ? 'Skip the current run and execute the queue?'
              : 'Stop the current run?',
        ),
        content: Text(
          queued > 0
              ? tr(
                  context,
                  '当前工具会中断，队列第一条会立即开始。Session 会继续保留。',
                  'The current tool will be interrupted and the first queued instruction will start. The session stays available.',
                )
              : tr(
                  context,
                  '当前 turn 会停止，已产生的文件修改会保留。',
                  'The current turn will stop. File changes already made will remain.',
                ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const LocalizedText('取消', english: 'Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: Text(
              queued > 0
                  ? tr(context, '跳过并执行队列', 'Skip and execute queue')
                  : tr(context, '停止当前', 'Stop current run'),
            ),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    try {
      await work.interrupt(startQueued: queued > 0);
    } catch (error) {
      if (mounted) notice(context, error);
    }
  }

  String modelLabel(Json model) => model['title'] ?? model['id'];

  String get chosenModelLabel {
    if (selectedModel != null) {
      final item = modelChoices
          .where((m) => m['id'] == selectedModel)
          .firstOrNull;
      return item == null ? selectedModel! : modelLabel(item);
    }
    if (currentModel != null) return currentModel!;
    return tr(context, '会话模型', 'Session model');
  }

  String get chosenEffortLabel =>
      selectedEffort ?? currentEffort ?? tr(context, '默认强度', 'Default effort');

  String toolPreview(String text) {
    final split = text.indexOf('\n\n');
    final head = (split < 0 ? text : text.substring(0, split))
        .replaceAll(RegExp(r'\s+'), ' ')
        .trim();
    final output = split < 0 ? '' : text.substring(split + 2).trim();
    if (output.isEmpty) return text;
    // Tool output is useful as evidence, but a full terminal dump makes the
    // mobile timeline hard to scan. Keep the collapsed preview to one line
    // and leave the complete result behind the existing expand action.
    final excerpt = output.replaceAll(RegExp(r'\s+'), ' ').trim();
    final compact = excerpt.length <= 180
        ? excerpt
        : '${excerpt.substring(0, 180)}…';
    return '$head · $compact';
  }

  bool toolNeedsCollapse(String text) {
    final split = text.indexOf('\n\n');
    return split >= 0 && text.substring(split + 2).trim().length > 180;
  }

  List<Json> _fileChanges(Json entry) => [
    for (final item in (entry['changes'] as List? ?? const []))
      if (item is Json && item['path'] is String) item,
  ];

  Color _diffColor(BuildContext context, String line) {
    final scheme = Theme.of(context).colorScheme;
    if (line.startsWith('+++') || line.startsWith('---')) {
      return scheme.onSurfaceVariant;
    }
    if (line.startsWith('+')) return Colors.green.shade700;
    if (line.startsWith('-')) return Colors.red.shade700;
    if (line.startsWith('@@')) return scheme.primary;
    return scheme.onSurface;
  }

  Future<void> _showDiff(Json entry) async {
    final changes = _fileChanges(entry);
    if (changes.isEmpty) return;
    await showModalBottomSheet<void>(
      context: context,
      useSafeArea: true,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (context) {
        final scheme = Theme.of(context).colorScheme;
        return FractionallySizedBox(
          heightFactor: .88,
          child: ListView(
            padding: const EdgeInsets.fromLTRB(14, 0, 14, 24),
            children: [
              Text(
                tr(context, '文件变更', 'File changes'),
                style: Theme.of(context).textTheme.titleLarge,
              ),
              const SizedBox(height: 8),
              for (final change in changes) ...[
                Row(
                  children: [
                    Icon(
                      Icons.insert_drive_file_outlined,
                      size: 17,
                      color: scheme.primary,
                    ),
                    const SizedBox(width: 6),
                    Expanded(
                      child: Text(
                        change['path'],
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(fontWeight: FontWeight.w700),
                      ),
                    ),
                    if (change['changeKind'] is String)
                      BadgeText(change['changeKind'], color: scheme.primary),
                  ],
                ),
                const SizedBox(height: 6),
                Container(
                  width: double.infinity,
                  padding: const EdgeInsets.all(10),
                  decoration: BoxDecoration(
                    color: scheme.surfaceContainerHighest,
                    borderRadius: BorderRadius.circular(10),
                  ),
                  child: SelectableText.rich(
                    TextSpan(
                      children: [
                        for (final line
                            in (change['diff'] as String? ?? '').split('\n'))
                          TextSpan(
                            text: '$line\n',
                            style: TextStyle(
                              color: _diffColor(context, line),
                              fontFamily: 'monospace',
                              fontSize: 12,
                              height: 1.35,
                            ),
                          ),
                      ],
                    ),
                  ),
                ),
                const SizedBox(height: 16),
              ],
            ],
          ),
        );
      },
    );
  }

  Widget _fileChangeCard(BuildContext context, Json entry) {
    final scheme = Theme.of(context).colorScheme;
    final changes = _fileChanges(entry);
    if (changes.isEmpty) return const SizedBox.shrink();
    final paths = changes.map((item) => item['path'] as String).toList();
    return Align(
      alignment: Alignment.center,
      child: SizedBox(
        width: double.infinity,
        child: Card(
          color: scheme.surfaceContainerHighest,
          margin: const EdgeInsets.only(bottom: 12),
          child: InkWell(
            borderRadius: BorderRadius.circular(12),
            onTap: () => _showDiff(entry),
            child: Padding(
              padding: const EdgeInsets.fromLTRB(12, 10, 8, 10),
              child: Row(
                children: [
                  Icon(Icons.difference_outlined, color: scheme.primary),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          tr(context, '文件变更', 'File changes'),
                          style: TextStyle(
                            color: scheme.primary,
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                        Text(
                          paths.join(' · '),
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(
                            fontSize: 12,
                            color: scheme.onSurfaceVariant,
                          ),
                        ),
                      ],
                    ),
                  ),
                  const Icon(Icons.chevron_right_rounded),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  Future<bool> _loadModels() async {
    if (loadingModels) return false;
    setState(() => loadingModels = true);
    try {
      final result = await node.models(share, allowCachedShare: true);
      if (!mounted) return false;
      modelChoices = (result['models'] as List? ?? const []).cast<Json>();
      currentModel = result['current'];
      currentEffort = result['currentEffort'];
      sessionEfforts = (result['efforts'] as List? ?? const []).cast<String>();
      return true;
    } catch (error) {
      if (mounted) notice(context, error);
      return false;
    } finally {
      if (mounted) setState(() => loadingModels = false);
    }
  }

  Future<void> chooseModel() async {
    if (!await _loadModels() || !mounted) return;
    await showModalBottomSheet<void>(
      context: context,
      showDragHandle: true,
      builder: (context) => SafeArea(
        child: ListView(
          shrinkWrap: true,
          padding: const EdgeInsets.fromLTRB(16, 0, 16, 24),
          children: [
            ListTile(
              title: Text(tr(context, '选择模型', 'Choose model')),
              subtitle: Text(
                tr(
                  context,
                  '不选择时沿用原生会话当前模型，只影响下一条指令。',
                  'Without a selection, the native session model is used. This affects the next instruction only.',
                ),
              ),
            ),
            ListTile(
              leading: const Icon(Icons.auto_awesome_outlined),
              title: const LocalizedText(
                '沿用会话模型',
                english: 'Use session model',
              ),
              subtitle: Text(
                currentModel ??
                    tr(
                      context,
                      '由原生 Agent 客户端决定',
                      'Chosen by the native Agent client',
                    ),
              ),
              trailing: selectedModel == null
                  ? const Icon(Icons.check, color: teal)
                  : null,
              onTap: () {
                setState(() {
                  selectedModel = null;
                  selectedEffort = null;
                });
                Navigator.pop(context);
              },
            ),
            for (final model in modelChoices)
              ListTile(
                leading: const Icon(Icons.smart_toy_outlined),
                title: Text(modelLabel(model)),
                subtitle: Text(model['id']),
                trailing: selectedModel == model['id']
                    ? const Icon(Icons.check, color: teal)
                    : null,
                onTap: () {
                  setState(() {
                    selectedModel = model['id'];
                    selectedEffort = null;
                  });
                  Navigator.pop(context);
                },
              ),
            if (modelChoices.isEmpty)
              Padding(
                padding: EdgeInsets.all(20),
                child: LocalizedText(
                  '当前客户端没有返回可切换的模型，将继续使用会话默认模型。',
                  english:
                      'The client returned no selectable models. The session default will be used.',
                ),
              ),
          ],
        ),
      ),
    );
  }

  Future<void> chooseEffort() async {
    if (!await _loadModels() || !mounted) return;
    final rawModelId = selectedModel ?? currentModel;
    // OpenCode reports the active variant as provider/model#variant.  The
    // model catalog stores variants in the model row, so compare its base id.
    final modelId = rawModelId?.split('#').first;
    final model = modelChoices
        .where((item) => item['id'] == modelId)
        .firstOrNull;
    final efforts =
        (model?['efforts'] as List?)?.cast<String>() ?? sessionEfforts;
    if (efforts.isEmpty) {
      notice(
        context,
        tr(
          context,
          '当前模型没有可选的推理强度',
          'This model has no selectable reasoning levels.',
        ),
      );
      return;
    }
    await showModalBottomSheet<void>(
      context: context,
      showDragHandle: true,
      builder: (context) => SafeArea(
        child: ListView(
          shrinkWrap: true,
          padding: const EdgeInsets.only(bottom: 24),
          children: [
            ListTile(
              title: const LocalizedText('推理强度', english: 'Reasoning effort'),
              subtitle: Text(
                model == null
                    ? tr(context, '当前模型', 'Current model')
                    : modelLabel(model),
              ),
            ),
            ListTile(
              title: const LocalizedText('默认', english: 'Default'),
              trailing: selectedEffort == null
                  ? const Icon(Icons.check, color: teal)
                  : null,
              onTap: () {
                setState(() => selectedEffort = null);
                Navigator.pop(context);
              },
            ),
            for (final effort in efforts)
              ListTile(
                title: Text(effort),
                trailing: selectedEffort == effort
                    ? const Icon(Icons.check, color: teal)
                    : null,
                onTap: () {
                  setState(() => selectedEffort = effort);
                  Navigator.pop(context);
                },
              ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final available = node.canSend && known;
    final status = !known
        ? tr(context, '已停止分享', 'Sharing stopped')
        : node.connecting
        ? tr(context, '正在同步', 'Syncing')
        : !node.online
        ? tr(context, '电脑离线', 'Computer offline')
        : switch (state) {
            'idle' => tr(context, '可以继续', 'Ready'),
            'waiting' =>
              prompt == null
                  ? tr(context, '等待中', 'Waiting')
                  : tr(context, '等你确认', 'Needs your confirmation'),
            'running' => tr(context, '进行中', 'Running'),
            'failed' => tr(context, '上一轮未完成', 'Previous run incomplete'),
            'offline' => tr(context, '$agent 未就绪', '$agent not ready'),
            'unknown' => tr(context, '$agent 读取超时', '$agent read timed out'),
            _ => tr(context, '正在连接', 'Connecting'),
          };
    final reason = !node.online
        ? tr(
            context,
            '电脑离线，连接恢复后会自动读取最新进度。',
            'The computer is offline. Latest progress will be read after it reconnects.',
          )
        : unavailableReason != null
        ? localizedError(context, unavailableReason!)
        : tr(
            context,
            '$agent 尚未就绪，请先在电脑上启动并登录原生客户端。',
            '$agent is not ready. Start and sign in to the native client on the computer first.',
          );
    final canStop =
        available &&
        work.controls.contains('interrupt') &&
        (state == 'running' || state == 'waiting');
    final canModel = work.controls.contains('model');
    final canEffort = work.controls.contains('effort');
    final timeline = work.displayTimeline();
    final lastResult = entries
        .where(
          (row) =>
              row['role'] == 'assistant' &&
              row['live'] != true &&
              (row['text'] as String? ?? '').trim().isNotEmpty &&
              const {null, 'final', 'final_answer'}.contains(row['phase']),
        )
        .lastOrNull;
    return PopScope(
      canPop: !sending && !interrupting,
      child: Scaffold(
        appBar: AppBar(
          title: Tooltip(
            message: sessionTitle(widget.share),
            child: Text(
              sessionTitle(widget.share),
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700),
            ),
          ),
          actions: [
            IconButton(
              onPressed: node.connecting ? null : () => refresh(force: true),
              icon: manualRefreshing || node.connecting
                  ? const SizedBox.square(
                      dimension: 18,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  : const Icon(Icons.refresh_rounded),
              tooltip: tr(context, '重新读取最新进度', 'Read latest progress'),
            ),
            IconButton(
              onPressed: sending || interrupting ? null : exitToWorkbench,
              icon: const Icon(Icons.dashboard_outlined),
              tooltip: tr(context, '回到工作台', 'Back to Workbench'),
            ),
          ],
        ),
        body: SafeArea(
          child: Center(
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 760),
              child: Column(
                children: [
                  Container(
                    margin: const EdgeInsets.fromLTRB(14, 4, 14, 4),
                    padding: const EdgeInsets.fromLTRB(12, 6, 8, 6),
                    decoration: BoxDecoration(
                      color: scheme.surface,
                      borderRadius: BorderRadius.circular(14),
                      border: Border.all(color: scheme.outlineVariant),
                    ),
                    child: Row(
                      crossAxisAlignment: CrossAxisAlignment.center,
                      children: [
                        Container(
                          width: 30,
                          height: 30,
                          decoration: BoxDecoration(
                            color: teal.withValues(alpha: .1),
                            borderRadius: BorderRadius.circular(10),
                          ),
                          child: const Icon(
                            Icons.smart_toy_outlined,
                            color: teal,
                            size: 19,
                          ),
                        ),
                        const SizedBox(width: 8),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            mainAxisAlignment: MainAxisAlignment.center,
                            children: [
                              Text(
                                '$agent · ${node.label}',
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                                style: const TextStyle(
                                  fontSize: 14,
                                  fontWeight: FontWeight.w700,
                                ),
                              ),
                            ],
                          ),
                        ),
                        if (known)
                          PopupMenuButton<String>(
                            enabled:
                                !node.connecting &&
                                !manualRefreshing &&
                                !loadingModels,
                            tooltip: tr(context, '会话设置', 'Session settings'),
                            icon: loadingModels
                                ? const SizedBox.square(
                                    dimension: 18,
                                    child: CircularProgressIndicator(
                                      strokeWidth: 2,
                                    ),
                                  )
                                : Icon(
                                    canModel || canEffort
                                        ? Icons.tune_rounded
                                        : Icons.more_horiz_rounded,
                                    size: 20,
                                  ),
                            onSelected: (value) {
                              if (value == 'result' && lastResult != null) {
                                readResult(lastResult);
                              } else if (value == 'resync') {
                                unawaited(recoverSession());
                              } else if (value == 'model') {
                                unawaited(chooseModel());
                              } else {
                                unawaited(chooseEffort());
                              }
                            },
                            itemBuilder: (context) => [
                              if (canModel && available)
                                PopupMenuItem(
                                  value: 'model',
                                  child: Text(
                                    tr(
                                      context,
                                      '模型 · $chosenModelLabel',
                                      'Model · $chosenModelLabel',
                                    ),
                                  ),
                                ),
                              if (canEffort && available)
                                PopupMenuItem(
                                  value: 'effort',
                                  child: Text(
                                    tr(
                                      context,
                                      '推理强度 · $chosenEffortLabel',
                                      'Reasoning · $chosenEffortLabel',
                                    ),
                                  ),
                                ),
                              if (lastResult != null)
                                PopupMenuItem(
                                  value: 'result',
                                  child: Text(
                                    tr(context, '阅读最近结果', 'Read latest result'),
                                  ),
                                ),
                              PopupMenuItem(
                                value: 'resync',
                                enabled: !sending && !interrupting,
                                child: Text(
                                  tr(context, '重新同步本会话', 'Resync this session'),
                                ),
                              ),
                            ],
                          ),
                        if (canStop)
                          Tooltip(
                            message: queued > 0
                                ? tr(
                                    context,
                                    '跳过当前，立即执行队列',
                                    'Skip current and execute queue',
                                  )
                                : tr(context, '停止当前运行', 'Stop current run'),
                            child: IconButton(
                              onPressed: interrupting || sending
                                  ? null
                                  : interrupt,
                              style: actionButtonStyle(scheme),
                              icon: interrupting
                                  ? const SizedBox.square(
                                      dimension: 16,
                                      child: CircularProgressIndicator(
                                        strokeWidth: 2,
                                      ),
                                    )
                                  : Icon(
                                      queued > 0
                                          ? Icons.skip_next_rounded
                                          : Icons.stop_circle_outlined,
                                      size: 18,
                                    ),
                            ),
                          ),
                        const SizedBox(width: 2),
                        BadgeText(
                          status,
                          color: state == 'waiting'
                              ? teal
                              : state == 'offline' ||
                                    state == 'unknown' ||
                                    !available
                              ? amber
                              : teal,
                        ),
                      ],
                    ),
                  ),
                  if ((state == 'offline' || state == 'unknown') && known)
                    Container(
                      margin: const EdgeInsets.fromLTRB(14, 0, 14, 6),
                      padding: const EdgeInsets.symmetric(
                        horizontal: 14,
                        vertical: 10,
                      ),
                      decoration: BoxDecoration(
                        color: scheme.tertiaryContainer,
                        borderRadius: BorderRadius.circular(14),
                        border: Border.all(color: amber.withValues(alpha: .3)),
                      ),
                      child: Row(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          const Icon(Icons.warning_amber_rounded, color: amber),
                          const SizedBox(width: 9),
                          Expanded(
                            child: Text(
                              reason,
                              style: const TextStyle(fontSize: 13),
                            ),
                          ),
                        ],
                      ),
                    ),
                  Expanded(
                    child: timeline.isEmpty
                        ? Center(
                            child: SingleChildScrollView(
                              child: Hint(
                                Icons.terminal_rounded,
                                tr(context, '开始工作', 'Start working'),
                                state == 'offline' || state == 'unknown'
                                    ? reason
                                    : tr(
                                        context,
                                        '描述下一步要做的事，$agent 会在这台电脑的原会话中继续。这里显示分享后的进度。',
                                        'Describe the next step. $agent will continue in the native session on this computer, and shared progress will appear here.',
                                      ),
                              ),
                            ),
                          )
                        : ListView.builder(
                            reverse: true,
                            keyboardDismissBehavior:
                                ScrollViewKeyboardDismissBehavior.onDrag,
                            padding: const EdgeInsets.all(16),
                            itemCount: timeline.length,
                            itemBuilder: (context, i) {
                              final e = timeline[timeline.length - 1 - i];
                              if (e['kind'] == 'file_change' &&
                                  _fileChanges(e).isNotEmpty) {
                                return _fileChangeCard(context, e);
                              }
                              final own =
                                  e['role'] == 'user' &&
                                  e['origin'] != 'native';
                              final intermediate =
                                  !own && e['role'] != 'assistant';
                              final role = e['role'];
                              final text = e['text'] as String? ?? '';
                              final finalAssistant =
                                  role == 'assistant' &&
                                  e['live'] != true &&
                                  (e['phase'] == 'final' ||
                                      e['phase'] == 'final_answer');
                              final liveAssistant =
                                  role == 'assistant' && !finalAssistant;
                              final entryId = ttsEntryId(share, e);
                              final collapsible =
                                  role == 'tool' && toolNeedsCollapse(text);
                              final collapsed =
                                  collapsible && !expandedTools.contains(text);
                              final displayText = collapsed
                                  ? toolPreview(text)
                                  : text;
                              final label = role == 'user'
                                  ? (own
                                        ? tr(context, '你', 'You')
                                        : tr(context, '原生会话', 'Native session'))
                                  : role == 'assistant'
                                  ? (liveAssistant
                                        ? tr(
                                            context,
                                            '$agent · 进行中',
                                            '$agent · In progress',
                                          )
                                        : agent)
                                  : role == 'tool'
                                  ? tr(context, '执行过程', 'Tool output')
                                  : tr(context, '进度', 'Progress');
                              final accent = role == 'user'
                                  ? scheme.primary
                                  : role == 'assistant'
                                  ? scheme.secondary
                                  : role == 'tool'
                                  ? scheme.tertiary
                                  : scheme.error;
                              final cardColor = role == 'user'
                                  ? scheme.primaryContainer
                                  : role == 'assistant'
                                  ? scheme.surface
                                  : role == 'tool'
                                  ? scheme.surfaceContainerHighest
                                  : scheme.tertiaryContainer;
                              final icon = role == 'user'
                                  ? Icons.person_outline_rounded
                                  : role == 'assistant'
                                  ? Icons.smart_toy_outlined
                                  : role == 'tool'
                                  ? Icons.terminal_rounded
                                  : Icons.timeline_rounded;
                              return Container(
                                width: double.infinity,
                                margin: const EdgeInsets.only(bottom: 12),
                                padding: const EdgeInsets.all(14),
                                decoration: BoxDecoration(
                                  color: cardColor,
                                  borderRadius: BorderRadius.circular(16),
                                  border: Border.all(
                                    color: accent.withValues(alpha: .18),
                                  ),
                                  boxShadow: const [
                                    BoxShadow(
                                      color: Color(0x080c3540),
                                      blurRadius: 8,
                                      offset: Offset(0, 3),
                                    ),
                                  ],
                                ),
                                child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Row(
                                      children: [
                                        Icon(icon, size: 16, color: accent),
                                        const SizedBox(width: 6),
                                        Text(
                                          label,
                                          style: TextStyle(
                                            color: accent,
                                            fontSize: 12,
                                            fontWeight: FontWeight.w700,
                                          ),
                                        ),
                                      ],
                                    ),
                                    const SizedBox(height: 7),
                                    MarkupText(
                                      displayText,
                                      dense: intermediate,
                                    ),
                                    if (role == 'assistant' &&
                                        text.trim().isNotEmpty)
                                      Align(
                                        alignment: Alignment.centerRight,
                                        child: Padding(
                                          padding: const EdgeInsets.only(
                                            top: 5,
                                          ),
                                          child: Row(
                                            mainAxisSize: MainAxisSize.min,
                                            children: [
                                              if (finalAssistant)
                                                IconButton(
                                                  tooltip: tr(
                                                    context,
                                                    '全屏阅读',
                                                    'Read full screen',
                                                  ),
                                                  icon: Icon(
                                                    Icons.open_in_full_rounded,
                                                    size: 17,
                                                    color: accent,
                                                  ),
                                                  onPressed: () =>
                                                      readResult(e),
                                                ),
                                              TtsButton(
                                                entryId,
                                                text,
                                                color: accent,
                                              ),
                                              MarkdownCopyButton(
                                                text,
                                                color: accent,
                                              ),
                                            ],
                                          ),
                                        ),
                                      ),
                                    if (collapsible)
                                      Align(
                                        alignment: Alignment.centerRight,
                                        child: TextButton.icon(
                                          onPressed: () => setState(() {
                                            if (collapsed) {
                                              expandedTools.add(text);
                                            } else {
                                              expandedTools.remove(text);
                                            }
                                          }),
                                          icon: Icon(
                                            collapsed
                                                ? Icons.unfold_more_rounded
                                                : Icons.unfold_less_rounded,
                                            size: 17,
                                          ),
                                          label: Text(
                                            collapsed
                                                ? tr(
                                                    context,
                                                    '展开完整结果',
                                                    'Show full output',
                                                  )
                                                : tr(
                                                    context,
                                                    '收起结果',
                                                    'Collapse output',
                                                  ),
                                          ),
                                        ),
                                      ),
                                  ],
                                ),
                              );
                            },
                          ),
                  ),
                  if (available && prompt != null)
                    ListTile(
                      tileColor: scheme.surface,
                      leading: const Icon(
                        Icons.front_hand_outlined,
                        color: amber,
                      ),
                      title: Text(
                        prompt!['kind'] == 'permission'
                            ? tr(context, '允许这次操作吗？', 'Allow this operation?')
                            : tr(
                                context,
                                '$agent 有问题想问你',
                                '$agent has a question for you',
                              ),
                      ),
                      trailing: FilledButton.tonal(
                        onPressed: () async {
                          await showProjectPrompt(
                            context,
                            node,
                            widget.share,
                            prompt!,
                          );
                          if (mounted) await refresh();
                        },
                        child: LocalizedText('查看', english: 'Review'),
                      ),
                    )
                  else if (receipt != null &&
                      work.unconfirmed.isEmpty &&
                      queued == 0 &&
                      !sending)
                    Padding(
                      padding: const EdgeInsets.all(8),
                      child: Text(
                        receipt!,
                        style: const TextStyle(color: teal),
                      ),
                    ),
                  if (known)
                    Material(
                      color: scheme.surface,
                      child: Padding(
                        padding: const EdgeInsets.fromLTRB(14, 10, 14, 12),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            if (pendingAttachments.isNotEmpty)
                              Padding(
                                padding: const EdgeInsets.only(bottom: 8),
                                child: Wrap(
                                  spacing: 6,
                                  runSpacing: 4,
                                  children: [
                                    for (final attachment in pendingAttachments)
                                      InputChip(
                                        avatar: const Icon(
                                          Icons.attach_file_rounded,
                                          size: 16,
                                        ),
                                        label: Text(
                                          attachment['name'] as String? ?? '附件',
                                          overflow: TextOverflow.ellipsis,
                                        ),
                                        onDeleted: attaching
                                            ? null
                                            : () => work.removeAttachment(
                                                attachment,
                                              ),
                                      ),
                                  ],
                                ),
                              ),
                            WorkQueue(work),
                            if (voiceMode)
                              Row(
                                crossAxisAlignment: CrossAxisAlignment.center,
                                children: [
                                  voiceRecorder(scheme),
                                  const SizedBox(width: 4),
                                  IconButton(
                                    onPressed: voiceRecording
                                        ? null
                                        : cancelVoiceMode,
                                    tooltip: tr(
                                      context,
                                      '取消听写',
                                      'Cancel dictation',
                                    ),
                                    style: actionButtonStyle(scheme),
                                    icon: const Icon(
                                      Icons.close_rounded,
                                      size: 20,
                                    ),
                                  ),
                                ],
                              )
                            else
                              Row(
                                crossAxisAlignment: CrossAxisAlignment.center,
                                children: [
                                  Expanded(
                                    child: TextField(
                                      controller: draft,
                                      readOnly: attaching,
                                      minLines: 1,
                                      maxLines: 4,
                                      maxLength: Wire.textLimit,
                                      decoration: InputDecoration(
                                        hintText: tr(
                                          context,
                                          '下一步要做什么？',
                                          'What should happen next?',
                                        ),
                                        counterText: '',
                                        fillColor:
                                            scheme.surfaceContainerHighest,
                                        filled: true,
                                        border: OutlineInputBorder(
                                          borderSide: BorderSide.none,
                                          borderRadius: BorderRadius.all(
                                            Radius.circular(18),
                                          ),
                                        ),
                                        enabledBorder: OutlineInputBorder(
                                          borderRadius: BorderRadius.all(
                                            Radius.circular(18),
                                          ),
                                          borderSide: BorderSide.none,
                                        ),
                                        focusedBorder: OutlineInputBorder(
                                          borderRadius: BorderRadius.all(
                                            Radius.circular(18),
                                          ),
                                          borderSide: BorderSide(
                                            color: scheme.primary,
                                            width: 1.5,
                                          ),
                                        ),
                                        contentPadding:
                                            const EdgeInsets.symmetric(
                                              horizontal: 14,
                                              vertical: 9,
                                            ),
                                        hintStyle: TextStyle(
                                          color: scheme.onSurfaceVariant,
                                        ),
                                      ),
                                    ),
                                  ),
                                  const SizedBox(width: 4),
                                  if (draft.text.trim().isEmpty) ...[
                                    Tooltip(
                                      message: tr(
                                        context,
                                        '添加附件',
                                        'Attach file',
                                      ),
                                      child: IconButton(
                                        onPressed: !available || attaching
                                            ? null
                                            : pickAttachments,
                                        style: actionButtonStyle(scheme),
                                        icon: attaching
                                            ? SizedBox.square(
                                                dimension: 17,
                                                child:
                                                    CircularProgressIndicator(
                                                      strokeWidth: 2,
                                                      value: attachmentProgress,
                                                    ),
                                              )
                                            : const Icon(
                                                Icons.add_rounded,
                                                size: 20,
                                              ),
                                      ),
                                    ),
                                    const SizedBox(width: 2),
                                    Tooltip(
                                      message: tr(
                                        context,
                                        '语音听写',
                                        'Voice dictation',
                                      ),
                                      child: IconButton(
                                        onPressed: !available || attaching
                                            ? null
                                            : enterVoiceMode,
                                        style: actionButtonStyle(scheme),
                                        icon: const Icon(
                                          Icons.mic_none_rounded,
                                          size: 20,
                                        ),
                                      ),
                                    ),
                                  ] else
                                    Tooltip(
                                      message: sending
                                          ? tr(context, '提交中', 'Sending')
                                          : (state == 'running' ||
                                                    state == 'waiting') &&
                                                !work.canSubmit
                                          ? tr(
                                              context,
                                              '当前运行中，草稿已保留',
                                              'Running. Draft kept for the next turn.',
                                            )
                                          : state == 'running'
                                          ? tr(context, '插入当前', 'Steer current')
                                          : tr(context, '发送', 'Send'),
                                      child: IconButton(
                                        onPressed: work.canSubmit
                                            ? submit
                                            : null,
                                        style: actionButtonStyle(scheme),
                                        icon: sending
                                            ? const SizedBox.square(
                                                dimension: 17,
                                                child:
                                                    CircularProgressIndicator(
                                                      strokeWidth: 2,
                                                    ),
                                              )
                                            : const Icon(
                                                Icons.arrow_upward_rounded,
                                                size: 20,
                                              ),
                                      ),
                                    ),
                                ],
                              ),
                          ],
                        ),
                      ),
                    ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
