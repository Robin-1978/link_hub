import 'package:flutter/material.dart';

import 'development.dart';
import 'identity.dart';
import 'session.dart';
import 'ui.dart';

/// Only opaque handles leave this page. Native paths and session IDs stay on the node.
class ProjectPicker extends StatefulWidget {
  const ProjectPicker(
    this.node,
    this.source, {
    this.parent,
    this.folders = false,
    super.key,
  });

  final NodeSession node;
  final Json source;
  final Json? parent;
  final bool folders;

  @override
  State<ProjectPicker> createState() => _PickerState();
}

class _PickerState extends State<ProjectPicker> {
  NodeSession get node => widget.node;
  String get source => widget.source['id'];
  bool get folders => widget.folders;
  bool get sessions => !folders && widget.parent != null;
  bool get available => node.hasSource(source);
  final search = TextEditingController();
  List<Json> rows = [];
  Json? directory;
  bool loading = false, opening = false, failed = false;
  String? failure;
  int revision = 0;

  @override
  void initState() {
    super.initState();
    node.addListener(changed);
    load();
  }

  @override
  void dispose() {
    node.removeListener(changed);
    search.dispose();
    super.dispose();
  }

  void changed() {
    if (!available) {
      revision++;
      rows = [];
      directory = null;
      search.clear();
      loading = false;
      failed = true;
    }
    setState(() {});
  }

  Future<void> load({bool refresh = false}) async {
    if (loading || opening || !available) return;
    final ticket = ++revision;
    setState(() {
      loading = true;
      failed = false;
      failure = null;
    });
    try {
      final result = <Json>[];
      while (true) {
        final page = await node.catalog(
          source,
          project: widget.parent?['id'],
          folders: folders,
          offset: result.length,
          refresh: refresh,
        );
        if (!mounted || revision != ticket || !available) return;
        if (folders) directory = {'id': page['parent'], 'title': page['title']};
        final items = (page['items'] as List).cast<Json>();
        result.addAll(items);
        if (page['more'] != true || items.isEmpty) break;
      }
      rows = result;
    } catch (e) {
      if (mounted && revision == ticket) {
        failed = true;
        failure = e is LinkError ? e.message : '暂时无法读取列表';
      }
    } finally {
      if (mounted && revision == ticket) setState(() => loading = false);
    }
  }

  void enter({Json? parent, bool folders = false}) {
    FocusScope.of(context).unfocus();
    Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) => ProjectPicker(
          node,
          widget.source,
          parent: parent,
          folders: folders,
        ),
      ),
    );
  }

  Future<void> open({Json? session, bool newFolder = false}) async {
    if (opening || !available) return;
    FocusScope.of(context).unfocus();
    final project = (folders ? directory : widget.parent)!;
    setState(() => opening = true);
    try {
      final Json? share;
      if (session == null) {
        share = await showModalBottomSheet<Json>(
          context: context,
          useSafeArea: true,
          isScrollControlled: true,
          showDragHandle: true,
          builder: (_) => _NewSession(node, source, project, newFolder),
        );
      } else {
        share = await node.openProject(
          source,
          project['id'],
          session: session['id'],
        );
      }
      if (!mounted || !available || share == null) return;
      final selected = share;
      await Navigator.of(context).push(
        MaterialPageRoute(builder: (_) => DevelopmentPage(node, selected)),
      );
    } catch (e) {
      if (mounted) {
        notice(context, e is LinkError ? e.message : '无法打开该会话，请刷新后再试');
      }
    } finally {
      if (mounted) {
        setState(() => opening = false);
        if (ModalRoute.of(context)?.isCurrent == true) {
          await load(refresh: true);
        }
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final folder = folders ? directory : widget.parent;
    final filter = search.text.trim().toLowerCase();
    final visible = rows.where(
      (item) => (item['title'] as String).toLowerCase().contains(filter),
    );
    final busy = opening || loading;
    final type = folders
        ? '目录'
        : sessions
        ? '会话'
        : '项目';
    return Scaffold(
      appBar: AppBar(
        title: Text(
          folder?['title'] ?? (folders ? '选择目录' : '选择项目'),
          overflow: TextOverflow.ellipsis,
        ),
        actions: [
          IconButton(
            tooltip: '刷新',
            onPressed: busy || !available ? null : () => load(refresh: true),
            icon: const Icon(Icons.refresh_rounded),
          ),
        ],
      ),
      body: SafeArea(
        child: RefreshIndicator(
          onRefresh: () => load(refresh: true),
          child: PageList(
            children: [
              Text(
                [
                  node.label,
                  agentName(widget.source['provider']),
                  if (folders) '工作区' else if (sessions) '开发会话',
                ].join('  /  '),
                style: TextStyle(
                  color: scheme.onSurfaceVariant,
                  fontWeight: FontWeight.w500,
                ),
              ),
              if (!available)
                const Text('节点已离线或开发访问已关闭')
              else ...[
                if (folders && directory != null && !failed)
                  Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      FilledButton.icon(
                        onPressed: busy ? null : () => open(),
                        icon: const Icon(Icons.add_comment_outlined),
                        label: const Text('在此目录新建会话'),
                      ),
                      TextButton.icon(
                        onPressed: busy ? null : () => open(newFolder: true),
                        icon: const Icon(Icons.create_new_folder_outlined),
                        label: const Text('新建文件夹和会话'),
                      ),
                    ],
                  )
                else if (sessions)
                  FilledButton.icon(
                    onPressed: busy || failed ? null : () => open(),
                    icon: const Icon(Icons.add_rounded),
                    label: const Text('新建会话'),
                  )
                else if (!folders && widget.source['workspace'] == true)
                  Card(
                    child: ListTile(
                      onTap: opening ? null : () => enter(folders: true),
                      leading: const Icon(
                        Icons.drive_folder_upload_outlined,
                        color: teal,
                      ),
                      title: const Text('打开其他目录'),
                      subtitle: const Text('选择已有目录，或新建文件夹'),
                      trailing: const Icon(Icons.chevron_right_rounded),
                    ),
                  ),
                if (loading)
                  const LinearProgressIndicator()
                else if (failed) ...[
                  Text(
                    failure ??
                        (folders
                            ? '目录不可用，请返回上一级重新选择'
                            : '暂时无法读取$type，请确认电脑上的客户端可用。'),
                    style: const TextStyle(color: amber),
                  ),
                  OutlinedButton(
                    onPressed: () => load(refresh: true),
                    child: const Text('重试'),
                  ),
                ],
                if (!failed && rows.isNotEmpty) ...[
                  TextField(
                    controller: search,
                    onChanged: (_) => setState(() {}),
                    decoration: InputDecoration(
                      hintText: '搜索$type',
                      prefixIcon: const Icon(Icons.search_rounded),
                      suffixIcon: filter.isEmpty
                          ? null
                          : IconButton(
                              tooltip: '清空',
                              onPressed: () => setState(search.clear),
                              icon: const Icon(Icons.close),
                            ),
                    ),
                  ),
                  if (visible.isEmpty) const Center(child: Text('没有匹配结果')),
                  for (final item in visible)
                    Card(
                      child: ListTile(
                        onTap: busy
                            ? null
                            : () => sessions
                                  ? open(session: item)
                                  : enter(parent: item, folders: folders),
                        leading: Icon(
                          sessions
                              ? Icons.forum_outlined
                              : Icons.folder_outlined,
                          color: teal,
                        ),
                        title: Text(
                          item['title'],
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                        ),
                        subtitle: folders
                            ? null
                            : Text(
                                [
                                  if (!sessions) '${item['count']} 个会话',
                                  if (item['updatedAt'] > 0)
                                    stamp(
                                      DateTime.fromMillisecondsSinceEpoch(
                                        item['updatedAt'] * 1000,
                                      ),
                                    ),
                                ].join(' · '),
                              ),
                        trailing: const Icon(Icons.chevron_right_rounded),
                      ),
                    ),
                ] else if (!busy && !failed)
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 26),
                    child: Center(
                      child: Text(
                        folders
                            ? '没有子目录'
                            : sessions
                            ? '还没有会话，发条指令开始开发'
                            : '尚未发现项目',
                        style: TextStyle(color: scheme.onSurfaceVariant),
                      ),
                    ),
                  ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}

class _NewSession extends StatefulWidget {
  const _NewSession(this.node, this.source, this.project, this.newFolder);
  final NodeSession node;
  final String source;
  final Json project;
  final bool newFolder;

  @override
  State<_NewSession> createState() => _NewSessionState();
}

class _NewSessionState extends State<_NewSession> {
  final folder = TextEditingController(), instruction = TextEditingController();
  final request = 'new-${randomToken()}';
  bool sending = false, uncertain = false;
  String? error;

  @override
  void dispose() {
    folder.dispose();
    instruction.dispose();
    super.dispose();
  }

  Future<void> submit() async {
    if (sending || uncertain) return;
    final name = folder.text.trim();
    final text = instruction.text.trim();
    if (widget.newFolder &&
        (!RegExp(
              r'^[\p{L}\p{N}_-][\p{L}\p{N}_ .-]{0,79}$',
              unicode: true,
            ).hasMatch(name) ||
            name.endsWith('.'))) {
      setState(() => error = '请填写单个文件夹名，不能包含路径');
      return;
    }
    if (text.isEmpty) {
      setState(() => error = '请输入第一条指令');
      return;
    }
    setState(() {
      sending = true;
      error = null;
    });
    try {
      final share = await widget.node.openProject(
        widget.source,
        widget.project['id'],
        folder: widget.newFolder ? name : null,
        text: text,
        request: request,
      );
      if (mounted) Navigator.of(context).pop(share);
    } catch (e) {
      if (!mounted) return;
      setState(() {
        sending = false;
        uncertain = true;
        error = e is LinkError ? e.message : '未收到确认，请返回核对会话列表，避免重复提交';
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return PopScope(
      canPop: !sending,
      child: SingleChildScrollView(
        padding: EdgeInsets.fromLTRB(
          20,
          0,
          20,
          MediaQuery.viewInsetsOf(context).bottom + 20,
        ),
        child: SafeArea(
          top: false,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text('新建会话', style: Theme.of(context).textTheme.titleLarge),
              const SizedBox(height: 6),
              Text(
                '${widget.node.label}  /  ${widget.project['title']}',
                style: TextStyle(color: scheme.onSurfaceVariant),
              ),
              const SizedBox(height: 16),
              if (widget.newFolder) ...[
                TextField(
                  controller: folder,
                  autofocus: true,
                  enabled: !sending && !uncertain,
                  textInputAction: TextInputAction.next,
                  decoration: const InputDecoration(labelText: '新文件夹名称'),
                ),
                const SizedBox(height: 12),
              ],
              TextField(
                controller: instruction,
                autofocus: !widget.newFolder,
                enabled: !sending && !uncertain,
                minLines: 2,
                maxLines: 5,
                maxLength: 8192,
                decoration: const InputDecoration(
                  labelText: '第一条指令',
                  hintText: '希望 Agent 做什么？',
                ),
              ),
              if (error != null)
                Padding(
                  padding: const EdgeInsets.only(bottom: 12),
                  child: Text(error!, style: const TextStyle(color: amber)),
                ),
              FilledButton(
                onPressed: sending
                    ? null
                    : uncertain
                    ? () => Navigator.of(context).pop()
                    : submit,
                child: Text(
                  sending
                      ? '正在发送…'
                      : uncertain
                      ? '返回核对'
                      : '发送并开始',
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
