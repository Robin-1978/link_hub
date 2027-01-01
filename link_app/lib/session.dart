import 'dart:async';
import 'dart:io';
import 'dart:math';

import 'package:flutter/foundation.dart';
import 'package:path_provider/path_provider.dart';

import 'cache.dart';
import 'channel.dart';
import 'direct.dart';
import 'identity.dart';
import 'wire.dart';
import 'work.dart';
import 'attachment_service.dart';

typedef ChatDraft = ({String text, String? capability, Json? reply});

// The authenticated device channel also accepts the existing NodeStatus
// control query. It lets older Nodes report their version before they learn
// the optional nodeVersion snapshot field.
const _nodeStatusMethod = 'NodeStatus';

class History {
  final List<Json> events;
  final int? before;
  History(this.events, this.before);

  factory History.read(Json page) =>
      History((page['events'] as List).cast<Json>(), page['nextBefore']);

  History prepend(History older) {
    final ids = events.map((e) => e['eventId']).toSet();
    return History([
      ...older.events.where((e) => !ids.contains(e['eventId'])),
      ...events,
    ], older.before);
  }

  History refreshed(History? prior) {
    if (prior == null || events.isEmpty) return this;
    final first = prior.events.indexWhere(
      (e) => e['eventId'] == events.first['eventId'],
    );
    return first > 0
        ? prepend(History(prior.events.take(first).toList(), prior.before))
        : this;
  }
}

class NodeSession extends ChangeNotifier {
  NodeSession(
    this.device, {
    this.connect = connectAuto,
    this.onApproved,
    this.onAlert,
    this.cache,
  }) {
    _attachments = AttachmentService(
      call: _attachmentCall,
      online: () => online,
    );
  }
  final void Function(String device, Json alert)? onAlert;
  final DeviceCache? cache;
  Json? _ownerSnapshot;
  Json? get _identity => _selected == null
      ? _ownerSnapshot
      : identities.where((i) => i['self'] == address).firstOrNull;
  int _cacheGeneration = 0;
  Device device;
  final Future<Channel> Function(Device) connect;
  final Future<void> Function(Device)? onApproved;
  String? _selected;
  String get actor => _selected ?? device.endpoint.owner;
  String get address => '$label/$actor';
  Json? admin;
  Json get attachmentStats => admin?['attachments'] as Json? ?? const {};
  bool get personal => actor == device.endpoint.owner;
  List<Json> get projects =>
      (admin?['development'] as List?)?.cast<Json>() ?? const [];
  List<Json> get sources =>
      (admin?['developmentSources'] as List?)?.cast<Json>() ?? const [];

  bool hasSource(String id) => canSend && sources.any((s) => s['id'] == id);

  Json? cachedDevelopment(String share) => cache?.development(share);

  late final AttachmentService _attachments;

  // Share only concurrent reads. DeviceCache owns history and WorkController
  // decides whether a notification during a read needs a follow-up.
  final _projectReads = <String, Future<Json>>{};
  Future<Json> readProject(String share) => _projectReads.putIfAbsent(
    share,
    () {
      late final Future<Json> read;
      read = project(share, allowCachedShare: true).whenComplete(() {
        if (identical(_projectReads[share], read)) _projectReads.remove(share);
      });
      return read;
    },
  );

  Future<void> cacheDevelopment(
    String share,
    Json page, {
    bool replace = false,
  }) async {
    await cache?.mergeDevelopment(share, page, replace: replace);
  }

  Future<Json> catalog(
    String source, {
    String? project,
    bool folders = false,
    required int offset,
    bool refresh = false,
  }) {
    if (!hasSource(source)) throw const LinkError('开发项目未连接');
    return _read(folders ? Wire.developmentFolders : Wire.developmentList, {
      'source': source,
      (folders ? 'parent' : 'project'): ?project,
      'offset': offset,
      if (!folders && refresh && offset == 0) 'refresh': true,
    }, project: true);
  }

  Future<Json> openProject(
    String source,
    String project, {
    String? session,
    String? folder,
    String? text,
    String? request,
  }) async {
    if (!hasSource(source)) throw const LinkError('开发项目未连接');
    final result = await _read(
      session == null ? Wire.developmentCreate : Wire.developmentOpen,
      {
        'source': source,
        'project': project,
        'session': ?session,
        'folder': ?folder,
        'text': ?text,
        'clientRequestId': ?request,
      },
      project: true,
    );
    if (result['state'] == 'unknown') {
      throw const LinkError('未能确认是否已创建，请刷新会话列表核对，避免重复提交');
    }
    if (result['state'] != 'opened') {
      throw const LinkError('本机客户端暂时无法打开会话，请检查目录和登录状态');
    }
    if (!projects.any((s) => s['id'] == result['share'])) {
      _apply(await _read(Wire.syncSnapshot, {}, project: true));
      notifyListeners();
    }
    return projects.firstWhere(
      (s) => s['id'] == result['share'],
      orElse: () => throw const LinkError('会话访问已关闭'),
    );
  }

  List<Json> get collaborations =>
      (admin?['collaborations'] as List?)?.cast<Json>() ?? const [];

  String? pendingPrompt(String share) =>
      projects.where((p) => p['id'] == share).firstOrNull?['pending'];

  Future<Json> answerProject(
    String share,
    String prompt,
    String decision, [
    Json? answers,
  ]) {
    if (!canSend || pendingPrompt(share) != prompt) {
      throw const LinkError('请求已经处理或已失效');
    }
    return _read(Wire.developmentReply, {
      'share': share,
      'prompt': prompt,
      'decision': decision,
      'answers': ?answers,
    }, project: true);
  }

  Future<Json> models(String share, {bool allowCachedShare = false}) {
    if (!canSend ||
        (!projects.any((p) => p['id'] == share) && !allowCachedShare)) {
      throw const LinkError('项目未连接或已停止分享');
    }
    return _read(Wire.developmentModels, {'share': share}, project: true);
  }

  Future<Json> interruptProject(
    String share, {
    bool allowCachedShare = false,
    bool startQueued = false,
  }) {
    if (!canSend ||
        (!projects.any((p) => p['id'] == share) && !allowCachedShare)) {
      throw const LinkError('项目未连接或已停止分享');
    }
    return _read(Wire.developmentInterrupt, {
      'share': share,
      'startQueued': startQueued,
    }, project: true);
  }

  Future<Json> systemSnapshot() => _read(Wire.systemSnapshot, {});

  Future<Json> project(
    String share, {
    String? text,
    String? request,
    String? model,
    String? effort,
    List<Json>? attachments,
    bool allowCachedShare = false,
  }) async {
    if (!canSend ||
        (!projects.any((p) => p['id'] == share) && !allowCachedShare)) {
      throw const LinkError('项目未连接或已停止分享');
    }
    final operation = text == null
        ? Wire.developmentRead
        : Wire.developmentSend;
    return _read(operation, {
      'share': share,
      'text': ?text,
      'model': ?model,
      'effort': ?effort,
      'attachments': ?attachments,
      if (text != null) 'clientRequestId': request!,
    }, project: true);
  }

  List<Json> get identities =>
      (admin?['identities'] as List?)?.cast<Json>() ?? const [];

  /// The Node-level view includes the currently bound identity. Admin bindings
  /// additionally expose every identity that can be selected on this Node.
  /// Keeping this view here lets the App group several legacy credentials for
  /// one Node without treating each credential as a separate Node.
  List<Json> get visibleIdentities {
    final result = <String, Json>{};
    if (_ownerSnapshot case final current?) {
      final self = current['self'];
      if (self is String) result[self] = current;
    }
    for (final identity in identities) {
      final self = identity['self'];
      if (self is String) result[self] = identity;
    }
    return result.values.toList(growable: false);
  }

  /// Stable physical Node key. The certificate pin prevents two Nodes that
  /// happen to use the same display name from being merged in the App.
  String get nodeKey =>
      '${device.endpoint.hub}\u0000${device.endpoint.node}\u0000${device.endpoint.pin}';
  Json get pairing => admin?['pairing'] ?? const <String, dynamic>{};
  Json get _scope => {if (_selected != null) 'asIdentity': _selected};
  String get label => device.endpoint.node;
  String? nodeVersion;
  String status = '未连接';
  DateTime? synced;
  bool online = false;
  Completer<void>? _connecting;
  bool get connecting => _connecting != null;
  bool writable = false;
  bool supportsThreads = false;
  // Increments as soon as the transport receives a sync.changed notification.
  // It is intentionally separate from revision, which only advances after the
  // full chat cache synchronization has finished.
  int changeSignal = 0;
  List? _changedProjects;
  bool projectChanged(String share) =>
      _changedProjects?.contains(share) ?? true;
  bool get canSend => online && writable;
  bool get canDraft =>
      writable ||
      (_ownerSnapshot == null && device.endpoint.writable && !device.pending);
  String get connectionPath => !online
      ? '离线'
      : _channel is AutoChannel && (_channel as AutoChannel).direct
      ? 'P2P 直连'
      : 'Hub 中继';
  List<Json> peers = [];
  List<String> rooms = [];
  List<String> get conversations => [
    for (final peer in peers) peer['address'] as String,
    for (final room in rooms) '#$room',
  ];
  final history = <String, History>{};
  // Only in memory, scoped to this binding and the active sender. A draft
  // never enters the transport until the user explicitly presses Send.
  final _drafts = <(String, String, String?), ChatDraft>{};
  ChatDraft? draft(String peer, String? thread) =>
      _drafts[(address, peer, thread)];
  Iterable<String> draftThreads(String peer) sync* {
    for (final (sender, target, id) in _drafts.keys) {
      if (sender == address && target == peer && id != null) yield id;
    }
  }

  void keepDraft(String peer, String? thread, ChatDraft? value) {
    if (_disposed || !conversations.contains(peer)) return;
    final key = (address, peer, thread);
    final previous = _drafts.remove(key);
    if (value != null) _drafts[key] = value;
    if (previous != value) _notify();
  }

  final _outstanding = <String, Json>{};
  final _sending = <String>{};
  bool get awaitingReceipt => _sending.isNotEmpty || _outstanding.isNotEmpty;
  Json? outstanding(String peer) => _outstanding[peer];
  int revision = 0;

  Channel? _channel;
  Timer? _retry;
  Timer? _conversationFallback;
  final _watchedPeers = <String>{};
  bool _disposed = false;
  bool get syncDelayed => online && _retry != null;
  bool get reconnecting => !online && _retry != null;
  Future<void>? _syncFuture;
  bool _changed = false;
  Json? _changeHint;
  int _attempt = 0;

  Future<void> restore(Map<String, String> records) async {
    final local = cache!;
    await local.restore(records);
    if (_disposed) return;
    // Cached contacts only enable offline reading. Never restore admin rights.
    for (final chat in local.chats.values.where((c) => c.actor == address)) {
      if (chat.peer.startsWith('#')) {
        rooms.add(chat.peer.substring(1));
      } else {
        peers.add({
          'address': chat.peer,
          'connected': false,
          'path': 'offline',
          'allowedIncomingTasks': <String>[],
        });
      }
      history[chat.peer] = History(chat.messages, chat.before);
      supportsThreads = true;
    }
    _notify();
  }

  Future<void> configureCache(int days, {bool clear = false}) async {
    final local = cache!;
    _cacheGeneration++;
    local.days = days;
    if (clear || days == 0) {
      await local.clear();
      await trimAttachmentFiles(clear: true);
      if (clear) _drafts.clear();
      if (!online) history.clear();
    } else {
      await expireCache();
    }
    _notify();
  }

  Future<void> expireCache() async {
    final local = cache;
    if (local == null) return;
    await local.trim();
    await trimAttachmentFiles();
    for (final chat in local.chats.values.where((c) => c.actor == address)) {
      history[chat.peer] = History(chat.messages, chat.before);
    }
    _notify();
  }

  Future<void> trimAttachmentFiles({bool clear = false}) async {
    late final Directory documents;
    try {
      documents = await getApplicationDocumentsDirectory();
    } catch (_) {
      // Flutter unit tests and unsupported hosts do not register path_provider.
      return;
    }
    final directory = Directory('${documents.path}/attachments');
    if (!await directory.exists()) return;
    final keepDays = cache?.days ?? 30;
    final cutoff = DateTime.now().subtract(Duration(days: keepDays));
    await for (final entity in directory.list()) {
      if (entity is! File || entity.path.endsWith('.part')) continue;
      if (clear ||
          keepDays == 0 ||
          (await entity.stat()).modified.isBefore(cutoff)) {
        await entity.delete().catchError((_) => entity);
      }
    }
  }

  bool seen(String peer, Json event) =>
      cache?.seen(address, peer, event) ?? false;
  void markRead(String peer, Iterable<Json> events, {bool dismiss = false}) {
    final saved = cache?.mark(address, peer, events, dismiss: dismiss);
    if (saved == null) return;
    _notify();
    saved.catchError((Object _) {
      status = '无法保存已读状态';
      _notify();
    });
  }

  void _notify() {
    if (!_disposed) notifyListeners();
  }

  Future<void> start() async {
    if (online || _disposed) return;
    // A cold notification tap must await the same authenticated startup as Home.
    if (_connecting case final pending?) return pending.future;
    _retry?.cancel();
    _retry = null;
    final attempt = _connecting = Completer<void>();
    status = '连接中';
    _notify();
    try {
      final channel = await connect(device);
      if (_disposed) {
        channel.close();
        return;
      }
      _channel = channel;
      channel.closed.then((error) {
        if (_channel == channel) _disconnect(error);
      });
      channel.changes.listen((hint) {
        if (_channel == channel) {
          for (final alert
              in (hint['alerts'] as List? ?? const []).whereType<Json>()) {
            // Peer replies belong to their recipient. Session and approval
            // alerts have no recipient and go to the bound administrator.
            if (alert['agent'] == null ||
                alert['agent'] == device.endpoint.owner) {
              onAlert?.call(device.id, alert);
            }
          }
          _recordChangeHint(hint);
          _changedProjects = hint['projects'] as List?;
          changeSignal++;
          _changed = true;
          _notify();
          if (online) unawaited(refresh());
        }
      });
      // A subscription starts at the current revision. Retain only the last
      // in-memory view across a broken connection, never replay a cold inbox.
      final reconnect = synced != null && onAlert != null;
      final before = reconnect ? projects : const <Json>[];
      final routes = reconnect ? collaborations : const <Json>[];
      final prior = reconnect && personal
          ? Map.of(history)
          : const <String, History>{};
      final snapshot = await channel.call(Wire.eventsSubscribe);
      if (channel != _channel) return;
      _apply(snapshot);
      if (device.pending) {
        final approved = device.approved();
        await onApproved?.call(approved);
        if (_channel != channel) return;
        device = approved;
      }
      _connecting = null;
      online = true;
      status = '在线';
      _notify();
      await _readNodeVersion(channel);
      await _sync(channel, initial: true);
      if (reconnect && _channel == channel && canSend) {
        _recoverAlerts(before, routes, prior);
      }
    } catch (e) {
      if (identical(_connecting, attempt)) _disconnect(_problem(e));
    } finally {
      attempt.complete();
    }
  }

  void _recoverAlerts(
    List<Json> before,
    List<Json> routes,
    Map<String, History> prior,
  ) {
    final previous = {for (final p in before) p['id']: p};
    for (final project in projects) {
      final share = project['id'];
      final old = previous[share];
      if (project['pending'] != null && project['pending'] != old?['pending']) {
        onAlert?.call(device.id, {'kind': 'permission', 'share': share});
      } else if (const {'running', 'waiting'}.contains(old?['state']) &&
          const {'failed', 'idle'}.contains(project['state'])) {
        onAlert?.call(device.id, {
          'kind': project['state'] == 'idle' ? 'finished' : 'blocked',
          'share': share,
        });
      }
    }
    if (collaborations.any(
      (c) =>
          c['approved'] == false && !routes.any((old) => old['id'] == c['id']),
    )) {
      onAlert?.call(device.id, {'kind': 'approval'});
    }
    if (!personal) return;
    for (final entry in prior.entries) {
      final peer = entry.key;
      final current = history[peer]?.events;
      if (peer.startsWith('#') ||
          current == null ||
          identical(entry.value.events, current)) {
        continue;
      }
      final last = entry.value.events.lastOrNull?['eventId'];
      // Only notify on a provable new event after the pre-disconnect window.
      final index = last == null
          ? -1
          : current.lastIndexWhere((e) => e['eventId'] == last);
      if (last != null && index < 0) continue;
      for (var i = current.length - 1; i > index; i--) {
        final event = current[i];
        if (event['sender'] != peer ||
            event['caseId'] == null ||
            seen(peer, event)) {
          continue;
        }
        final kind = switch (workTypeOf(event)) {
          'input_required' => 'question',
          'error' => 'blocked',
          'result' => 'result',
          _ => null,
        };
        if (kind == null) continue;
        onAlert?.call(device.id, {
          'kind': kind,
          'agent': actor,
          'peer': peer,
          'caseId': event['caseId'],
        });
        break;
      }
    }
  }

  LinkError _problem(Object e) =>
      e is LinkError ? e : const LinkError('连接或同步失败，请检查设备授权');

  Future<void> _readNodeVersion(Channel channel) async {
    if (nodeVersion != null) return;
    try {
      final result = await channel.call(_nodeStatusMethod);
      final value = result['version'];
      if (value is String && value.isNotEmpty && channel == _channel) {
        nodeVersion = value;
        _notify();
      }
    } catch (_) {
      // Older or restricted Nodes may not expose the control query. The
      // optional snapshot field remains the primary source when available.
    }
  }

  void _recordChangeHint(Json hint) {
    // An empty notification is the safe full-refresh form. Newer Nodes send
    // per-identity peer hints, which can be merged while a sync is in flight.
    if (hint.isEmpty || (hint['changes'] is! Json && hint['admin'] is! bool)) {
      _changeHint = const <String, dynamic>{};
      return;
    }
    final prior = _changeHint;
    if (prior == null || prior.isEmpty) {
      _changeHint = hint;
      return;
    }
    final merged = <String, dynamic>{
      'admin': prior['admin'] == true || hint['admin'] == true,
      'changes': <String, dynamic>{
        ...((prior['changes'] as Json?) ?? const {}),
        ...((hint['changes'] as Json?) ?? const {}),
      },
    };
    final changes = merged['changes'] as Json;
    for (final entry in (hint['changes'] as Json? ?? const {}).entries) {
      final old = (prior['changes'] as Json?)?[entry.key];
      final next = entry.value;
      if (old is Json && next is Json) {
        changes[entry.key] = {
          ...old,
          ...next,
          'peers': <dynamic>{
            ...((old['peers'] as List?) ?? const []),
            ...((next['peers'] as List?) ?? const []),
          }.toList(),
        };
      }
    }
    _changeHint = merged;
  }

  void _disconnect(LinkError error) {
    if (_disposed) return;
    final channel = _channel;
    _channel = null;
    channel?.close();
    _connecting = null;
    online = _changed = false;
    _syncFuture = null;
    _changeHint = null;
    _projectReads.clear();
    _changedProjects = null;
    status = error.message;
    _retry?.cancel();
    _retry = null;
    _conversationFallback?.cancel();
    _conversationFallback = null;
    if (error.retry && !device.pending) {
      final seconds = min(30, 1 << min(5, _attempt++));
      status += ' · $seconds 秒后重试';
      _retry = Timer(Duration(seconds: seconds), start);
    }
    _notify();
  }

  void _apply(Json snapshot) {
    if (snapshot['self'] != device.endpoint.address ||
        snapshot['human'] != true ||
        snapshot['name'] != device.endpoint.owner) {
      throw const LinkError('节点返回的身份与本机绑定不一致');
    }
    writable = snapshot['writable'] == true && device.endpoint.writable;
    final version = snapshot['nodeVersion'];
    nodeVersion = version is String && version.isNotEmpty ? version : null;
    supportsThreads = snapshot['threads'] == true;
    _ownerSnapshot = snapshot;
    admin = device.endpoint.admin ? snapshot['admin'] as Json? : null;
    if (device.endpoint.admin && admin == null) {
      throw const LinkError('Node 管理权限尚未确认，请检查授权');
    }
    if (_identity == null) {
      _selected = null;
      history.clear();
    }
    final visible = {
      for (final i in [snapshot, ...identities]) i['self']: i,
    };
    _drafts.removeWhere((key, _) {
      final actor = visible[key.$1];
      if (actor == null || !writable) return true;
      return key.$2.startsWith('#')
          ? !(actor['rooms'] as List).contains(key.$2.substring(1))
          : !(actor['peers'] as List).any((p) => p['address'] == key.$2);
    });
    _setContacts(_identity!);
  }

  void _setContacts(Json identity) {
    peers = (identity['peers'] as List)
        .cast<Json>()
        .where((peer) => peer['internal'] != true)
        .toList(growable: false);
    rooms = (identity['rooms'] as List).cast<String>();
    final visible = conversations.toSet();
    history.removeWhere((peer, _) => !visible.contains(peer));
    _outstanding.removeWhere((peer, _) => !visible.contains(peer));
  }

  Future<void> selectIdentity(String name) async {
    if (!online || admin == null) throw const LinkError('需要在线 Node 管理绑定');
    if (name == actor) return;
    if (awaitingReceipt) throw const LinkError('请先核对上次提交的结果');
    final identity = identities.firstWhere((i) => i['name'] == name);
    _selected = name == device.endpoint.owner ? null : name;
    _projectReads.clear();
    history.clear();
    _setContacts(identity);
    _notify();
    await refresh();
  }

  Future<Json> manage(String operation, Json data) async {
    final channel = _channel;
    if (channel == null || !online || admin == null) {
      throw const LinkError('需要在线 Node 管理绑定');
    }
    final result = await channel.call(Wire.adminAction, {
      'operation': operation,
      'data': data,
    });
    if (_channel != channel) throw const LinkError('连接已更换，请核对节点状态');
    await refresh();
    return result;
  }

  Future<Json> clearConversation(String peer, String threadId) {
    if (!canSend || admin == null) {
      throw const LinkError('需要在线 Node 管理绑定');
    }
    return manage('conversation-clear', {
      'name': actor,
      'peer': peer,
      'threadId': threadId,
    });
  }

  /// Keep one low-frequency recovery timer for all open chat views. SSE and
  /// normal sync notifications remain the primary update path.
  void watchConversation(String peer) {
    if (_disposed || peer.isEmpty) return;
    _watchedPeers.add(peer);
    _scheduleConversationFallback();
  }

  void unwatchConversation(String peer) {
    _watchedPeers.remove(peer);
    if (_watchedPeers.isEmpty) {
      _conversationFallback?.cancel();
      _conversationFallback = null;
    }
  }

  void _scheduleConversationFallback() {
    _conversationFallback?.cancel();
    _conversationFallback = null;
    if (_disposed || !online || _watchedPeers.isEmpty) return;
    _conversationFallback = Timer(const Duration(seconds: 30), () async {
      if (_disposed || !online || _watchedPeers.isEmpty) return;
      final peers = List<String>.of(_watchedPeers);
      try {
        await Future.wait([
          for (final peer in peers) refreshConversation(peer),
        ], eagerError: false);
      } catch (_) {
        // A missed recovery read must not disable the next recovery window.
      } finally {
        _scheduleConversationFallback();
      }
    });
  }

  Future<void> refresh() async {
    if (!online) {
      _attempt = 0;
      return start();
    }
    _changed = true;
    await _sync(_channel!);
  }

  // Coalesce notifications. A receipt can change without introducing a new ID.
  Future<void> _sync(Channel channel, {bool initial = false}) async {
    if (_syncFuture case final active?) {
      _changed = true;
      return active;
    }
    late final Future<void> future;
    future = _syncImpl(channel, initial: initial).whenComplete(() {
      if (identical(_syncFuture, future)) _syncFuture = null;
    });
    _syncFuture = future;
    return future;
  }

  Future<void> _syncImpl(Channel channel, {required bool initial}) async {
    try {
      do {
        final snapshotNeeded = !initial || _changed;
        initial = false;
        _changed = false;
        final hint = _changeHint;
        _changeHint = null;
        final previousContacts = conversations.toSet();
        if (snapshotNeeded) {
          final snapshot = await channel.call(Wire.syncSnapshot);
          if (_channel != channel) return;
          try {
            _apply(snapshot);
          } catch (error) {
            // A snapshot cannot change the bound identity or silently
            // remove its admin grant. Do not retain a stale authorization.
            _disconnect(_problem(error));
            return;
          }
        }
        final targets = _syncTargets(hint, previousContacts);
        final identity = address;
        final local = cache;
        final generation = _cacheGeneration;
        final sync = _identity?['sync'] as Json?;
        if (local != null) {
          if (local.chats.values.any(
            (c) =>
                c.actor == identity &&
                (c.scope != sync?['scope'] ||
                    (c.cursor ?? 0) > (sync?['revision'] as int? ?? 0)),
          )) {
            history.clear();
          }
          await local.prune({
            for (final i in [_ownerSnapshot!, ...identities])
              if (i['sync'] is Json)
                i['self'] as String: i['sync']['scope'] as String,
          });
        }
        if (_channel != channel || identity != address) continue;
        for (var i = 0; i < targets.length; i += 4) {
          if (identity != address) break;
          await Future.wait(
            targets.skip(i).take(4).map((peer) async {
              if (local != null && sync != null) {
                final key = (identity, peer);
                final chat = local.chats.putIfAbsent(
                  key,
                  () => CachedChat(identity, peer, sync['scope']),
                );
                if (chat.cursor != null && chat.cursor! > sync['revision']) {
                  await local.reset(chat);
                }
                while (chat.cursor != sync['revision']) {
                  final page = await channel.call(Wire.messageSync, {
                    ..._scope,
                    'peer': peer,
                    'after': ?chat.cursor,
                  });
                  if (_channel != channel ||
                      identity != address ||
                      generation != _cacheGeneration) {
                    return;
                  }
                  if (page['more'] == true &&
                      (page['cursor'] as int) <= (chat.cursor ?? -1)) {
                    throw const LinkError('同步游标未推进');
                  }
                  await local.merge(chat, page);
                  if (page['more'] != true) break;
                }
                if (_channel != channel ||
                    identity != address ||
                    generation != _cacheGeneration) {
                  return;
                }
                history[peer] = History(
                  chat.messages,
                  chat.before,
                ).refreshed(history[peer]);
                return;
              }
              final page = History.read(
                await channel.call(Wire.messageList, {..._scope, 'peer': peer}),
              );
              if (_channel != channel || identity != address) return;
              history[peer] = page.refreshed(history[peer]);
            }),
          );
          if (_channel != channel) return;
        }
        synced = DateTime.now();
        revision++;
        _attempt = 0;
        _retry?.cancel();
        _retry = null;
        status = '在线';
        _notify();
        _scheduleConversationFallback();
      } while (_changed && _channel == channel);
    } catch (error) {
      // A failed snapshot request, history page or cache write does not
      // prove the transport died. Only Channel.closed owns that transition.
      if (_channel != channel || _disposed) return;
      _changeHint = const {};
      status = '同步延迟';
      _retry?.cancel();
      _retry = Timer(const Duration(seconds: 15), refresh);
      _notify();
    }
  }

  List<String> _syncTargets(Json? hint, Set<String> previousContacts) {
    final all = conversations;
    if (hint == null || hint.isEmpty) return all;
    if (hint['admin'] == true) return all;
    final changed = hint['changes'];
    if (changed is! Json) return all;
    // A changed contact list requires a complete pass after the snapshot.
    if (previousContacts.length != all.length ||
        !previousContacts.containsAll(all)) {
      return all;
    }
    final entry = changed[address];
    if (entry is! Json) return const [];
    final peers = entry['peers'];
    if (peers is! List) return all;
    return peers.whereType<String>().where(all.contains).toList();
  }

  Future<void> older(String peer) async {
    final channel = _channel;
    final identity = address;
    final current = history[peer];
    if (channel == null || current?.before == null) return;
    final page = await channel.call(Wire.messageList, {
      ..._scope,
      'peer': peer,
      'before': current!.before,
    });
    if (channel != _channel ||
        identity != address ||
        history[peer]?.before != current.before) {
      return;
    }
    history[peer] = history[peer]!.prepend(History.read(page));
    _notify();
  }

  Future<Json> listThreads(String peer, {int? before}) =>
      _read(Wire.threadList, {'peer': peer, 'before': ?before});

  Future<History> readThread(
    String peer,
    String id, {
    int? before,
    bool fresh = false,
  }) async {
    if (!fresh &&
        before == null &&
        _identity?['sync'] != null &&
        cache != null) {
      final page = history[peer];
      final matched =
          page?.events.where((e) => workOf(e)['threadId'] == id).toList() ?? [];
      if (matched.isNotEmpty) return History(matched, page?.before);
    }
    return History.read(
      await _read(Wire.messageList, {
        'peer': peer,
        'threadId': id,
        'before': ?before,
      }),
    );
  }

  /// Read the current non-threaded conversation directly from the Node. This
  /// keeps an open page current even while the background cache sync is still
  /// processing a larger snapshot.
  Future<void> refreshConversation(String peer) async {
    final page = History.read(
      await _read(Wire.messageList, {..._scope, 'peer': peer}),
    );
    if (!online || !conversations.contains(peer)) return;
    history[peer] = page.refreshed(history[peer]);
    _notify();
    _scheduleConversationFallback();
  }

  Future<Json> readCase(String caseId, int cursor) =>
      _read(Wire.caseGet, {'caseId': caseId, 'cursor': cursor});

  Future<Json> _attachmentCall(String method, Json params) async {
    final channel = _channel;
    if (channel == null || !canSend) throw const LinkError('节点离线或当前设备只读');
    final result = await channel.call(method, params);
    if (_channel != channel) {
      throw const LinkError('连接已更换，请重试附件操作');
    }
    return result;
  }

  Future<Json> uploadAttachment(
    File file, {
    String? mime,
    void Function(int done, int total)? onProgress,
  }) => _attachments.upload(file, mime: mime, onProgress: onProgress);

  Future<File> ensureAttachmentFile(
    Json attachment, {
    void Function(int done, int total)? onProgress,
  }) => _attachments.ensure(attachment, onProgress: onProgress);

  Future<String> downloadAttachment(
    Json attachment, {
    void Function(int done, int total)? onProgress,
  }) => _attachments.download(attachment, onProgress: onProgress);

  Future<void> openAttachment(Json attachment) => _attachments.open(attachment);

  Future<Json> _read(String method, Json params, {bool project = false}) async {
    final channel = _channel;
    final identity = address;
    if (channel == null || !online) throw const LinkError('节点离线');
    final page = await channel.call(method, {
      if (!project) ..._scope,
      ...params,
    });
    if (channel != _channel || (!project && identity != address)) {
      throw const LinkError('连接或身份已更换，请重新加载');
    }
    return page;
  }

  Future<void> send(
    String peer,
    String text, {
    String? capability,
    String? threadId,
    Json? reply,
    List<Json>? attachments,
  }) async {
    if (_outstanding.containsKey(peer)) throw const LinkError('请先核对上次提交的结果');
    if (text.trim().isEmpty || text.runes.length > Wire.textLimit) {
      throw const LinkError('请输入 1 至 ${Wire.textLimit} 个字符');
    }
    if (capability != null &&
        (peer.startsWith('#') || !Wire.skill.hasMatch(capability))) {
      throw const LinkError('任务需要单个联系人和有效的能力名');
    }
    final params = {
      ..._scope,
      'to': peer,
      'text': text,
      'clientRequestId': 'app-${randomToken()}',
      'attachments': ?attachments,
      'work': ?(capability == null ? null : {'capability': capability}),
      if (reply == null) 'threadId': ?threadId,
      if (reply != null) ...{
        'replyTo': reply['eventId'],
        'threadId': workOf(reply)['threadId'],
        if (reply['caseId'] case final String id) 'caseId': id,
      },
    };
    await _submit(peer, params);
  }

  Future<void> retry(String peer) => _submit(peer, _outstanding[peer]!);

  void discard(String peer) {
    _outstanding.remove(peer);
    _notify();
  }

  Future<void> _submit(String peer, Json params) async {
    if (!canSend || !conversations.contains(peer)) {
      throw const LinkError('当前无法向该会话发送');
    }
    // Conversation and delegated work share one durable device operation.
    // The optional `work` object selects the work path without changing the
    // transport or the app's composer.
    const method = Wire.messageSend;
    if (!_sending.add(peer)) throw const LinkError('正在等待发送结果');
    _notify();
    try {
      await _channel!.call(method, params);
      _outstanding.remove(peer);
      unawaited(refresh());
    } on LinkError catch (e) {
      if (e.retry) _outstanding[peer] = params;
      rethrow;
    } finally {
      _sending.remove(peer);
      _notify();
    }
  }

  @override
  void dispose() {
    _disposed = true;
    _retry?.cancel();
    _conversationFallback?.cancel();
    _conversationFallback = null;
    _watchedPeers.clear();
    _channel?.close();
    _channel = null;
    _projectReads.clear();
    super.dispose();
  }
}
