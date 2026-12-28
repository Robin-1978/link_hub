import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:crypto/crypto.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:path_provider/path_provider.dart';

import 'cache.dart';
import 'channel.dart';
import 'direct.dart';
import 'identity.dart';
import 'wire.dart';
import 'work.dart';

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
  static const _files = MethodChannel('dev.linkhub.link_app/files');
  NodeSession(
    this.device, {
    this.connect = connectAuto,
    this.onApproved,
    this.cache,
  });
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

  // Development pages and the workbench use the same native session source.
  // Keep the request and its latest page here so two widgets reacting to one
  // device event cannot start competing reads or let an older response win.
  final _projectSnapshots = <String, Json>{};
  final _projectReads = <String, Future<Json>>{};
  final _dirtyProjects = <String>{};
  int _projectEpoch = 0;

  Json? projectSnapshot(String share) => _projectSnapshots[share];

  void invalidateProject(String share) {
    _projectEpoch++;
    _dirtyProjects.add(share);
  }

  void _invalidateProjects() {
    _projectEpoch++;
    _dirtyProjects.addAll(_projectSnapshots.keys);
  }

  /// Read one native project page through the session-level coordinator.
  /// Concurrent callers share one request. If a device event arrives while a
  /// request is in flight, the stale response is discarded and read once more.
  Future<Json> readProject(String share, {bool force = true}) {
    final pending = _projectReads[share];
    if (pending != null) return pending;
    if (!force && !_dirtyProjects.contains(share)) {
      final cached = _projectSnapshots[share];
      if (cached != null) return Future<Json>.value(cached);
    }
    late final Future<Json> future;
    future = () async {
      for (var attempt = 0; attempt < 2; attempt++) {
        final epoch = _projectEpoch;
        final page = await project(share, allowCachedShare: true);
        if (epoch == _projectEpoch || attempt == 1) {
          _projectSnapshots[share] = page;
          _dirtyProjects.remove(share);
          return page;
        }
      }
      throw StateError('project read did not settle');
    }();
    _projectReads[share] = future;
    unawaited(
      future.then<void>(
        (_) {
          if (identical(_projectReads[share], future)) {
            _projectReads.remove(share);
          }
        },
        onError: (Object error, StackTrace stack) {
          if (identical(_projectReads[share], future)) {
            _projectReads.remove(share);
          }
        },
      ),
    );
    return future;
  }

  Future<void> cacheDevelopment(String share, Json page) async {
    await cache?.mergeDevelopment(share, page);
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

  Future<Json> interruptProject(String share, {bool allowCachedShare = false}) {
    if (!canSend ||
        (!projects.any((p) => p['id'] == share) && !allowCachedShare)) {
      throw const LinkError('项目未连接或已停止分享');
    }
    return _read(Wire.developmentInterrupt, {'share': share}, project: true);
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
    final result = await _read(operation, {
      'share': share,
      'text': ?text,
      'model': ?model,
      'effort': ?effort,
      'attachments': ?attachments,
      if (text != null) 'clientRequestId': request!,
    }, project: true);
    if (text != null) invalidateProject(share);
    return result;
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
  bool connecting = false;
  bool writable = false;
  bool supportsThreads = false;
  // Increments as soon as the transport receives a sync.changed notification.
  // It is intentionally separate from revision, which only advances after the
  // full chat cache synchronization has finished.
  int changeSignal = 0;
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
  bool _disposed = false;
  bool _syncing = false;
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
  void markRead(String peer, Iterable<Json> events) {
    final saved = cache?.mark(address, peer, events);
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
    if (connecting || online || _disposed) return;
    _retry?.cancel();
    connecting = true;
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
          _recordChangeHint(hint);
          _invalidateProjects();
          changeSignal++;
          _changed = true;
          _notify();
          if (online) unawaited(refresh());
        }
      });
      final snapshot = await channel.call(Wire.eventsSubscribe);
      if (channel != _channel) return;
      _apply(snapshot);
      if (device.pending) {
        final approved = device.approved();
        await onApproved?.call(approved);
        if (_channel != channel) return;
        device = approved;
      }
      connecting = false;
      online = true;
      status = '在线';
      _notify();
      await _readNodeVersion(channel);
      await _sync(channel, initial: true);
    } catch (e) {
      if (connecting) _disconnect(_problem(e));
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
    online = connecting = _syncing = _changed = false;
    _changeHint = null;
    _invalidateProjects();
    status = error.message;
    _retry?.cancel();
    if (error.retry && !device.pending) {
      final seconds = min(30, 1 << min(5, _attempt++));
      status += ' · $seconds 秒后重试';
      _retry = Timer(Duration(seconds: seconds), start);
    }
    _notify();
  }

  void _apply(Json snapshot) {
    _invalidateProjects();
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
    _projectSnapshots.clear();
    _dirtyProjects.clear();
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
    if (_syncing) {
      _changed = true;
      return _syncFuture ?? Future<void>.value();
    }
    _syncing = true;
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
          _apply(snapshot);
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
        _notify();
      } while (_changed && _channel == channel);
    } catch (e) {
      if (_channel == channel) _disconnect(_problem(e));
    } finally {
      if (_channel == channel) _syncing = false;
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
  }

  Future<Json> readCase(String caseId, int cursor) =>
      _read(Wire.caseGet, {'caseId': caseId, 'cursor': cursor});

  Future<Json> uploadAttachment(
    File file, {
    String? mime,
    void Function(int done, int total)? onProgress,
  }) async {
    final channel = _channel;
    if (channel == null || !canSend) throw const LinkError('节点离线或当前设备只读');
    final size = await file.length();
    if (size == 0 || size > 32 * 1024 * 1024) {
      throw const LinkError('附件大小需要在 1 字节至 32 MiB 之间');
    }
    final name = file.uri.pathSegments.last;
    final digest = await sha256.bind(file.openRead()).first;
    final metadata = <String, dynamic>{
      // AttachmentId uses a filename-safe alphabet that excludes '_' and '-'.
      'id': sha256
          .convert(utf8.encode(randomToken()))
          .toString()
          .substring(0, 32),
      'name': name,
      'mime': mime ?? _attachmentMime(name),
      'size': size,
      'sha256': digest.toString(),
    };
    var offset = 0;
    final input = await file.open();
    try {
      while (offset < size) {
        final data = await input.read(min(48 * 1024, size - offset));
        if (data.isEmpty) throw const LinkError('附件读取提前结束');
        final end = offset + data.length;
        final result = await channel.call(Wire.attachmentPut, {
          ...metadata,
          'offset': offset,
          'data': base64Encode(data),
          'complete': end == size,
        });
        if (result['nextOffset'] != end) {
          throw const LinkError('附件上传偏移未推进');
        }
        offset = end;
        onProgress?.call(offset, size);
      }
    } finally {
      await input.close();
    }
    if (_channel != channel) throw const LinkError('连接已更换，请重试附件上传');
    return metadata;
  }

  /// Return the verified private copy used by previews and exports. A cached
  /// copy remains previewable while the Node is temporarily offline.
  Future<File> ensureAttachmentFile(
    Json attachment, {
    void Function(int done, int total)? onProgress,
  }) async {
    final documents = await getApplicationDocumentsDirectory();
    final directory = Directory('${documents.path}/attachments');
    await directory.create(recursive: true);
    final id = attachment['id'] as String;
    final name = _safeAttachmentName(attachment['name'] as String? ?? '附件');
    final destination = File('${directory.path}/$id-$name');
    final part = File('${destination.path}.part');
    // Keep the user-visible download idempotent. The private copy is the
    // verified source for previews and the Android MediaStore export.
    if (await _validAttachmentCopy(destination, attachment)) {
      onProgress?.call(
        (attachment['size'] as num).toInt(),
        (attachment['size'] as num).toInt(),
      );
      return destination;
    }
    final channel = _channel;
    if (channel == null || !online) throw const LinkError('节点离线');
    var offset = 0;
    IOSink? output;
    try {
      output = part.openWrite(mode: FileMode.write);
      while (true) {
        final chunk = await channel.call(Wire.attachmentRead, {
          'id': id,
          'offset': offset,
          'limit': 48 * 1024,
        });
        if (chunk['attachment'] is! Json ||
            !_sameAttachment(chunk['attachment'] as Json, attachment) ||
            chunk['offset'] != offset) {
          throw const LinkError('附件元数据或偏移无效');
        }
        final data = base64Decode(chunk['data'] as String);
        if (chunk['nextOffset'] != offset + data.length) {
          throw const LinkError('附件下载偏移未推进');
        }
        output.add(data);
        offset += data.length;
        onProgress?.call(offset, (attachment['size'] as num).toInt());
        if (chunk['complete'] == true) break;
      }
      await output.flush();
      await output.close();
      output = null;
      if (offset != attachment['size'] ||
          (await sha256.bind(part.openRead()).first).toString() !=
              attachment['sha256']) {
        throw const LinkError('附件校验失败，文件已丢弃');
      }
      if (await destination.exists()) await destination.delete();
      await part.rename(destination.path);
      return destination;
    } catch (_) {
      await output?.close();
      await part.delete().catchError((_) => part);
      rethrow;
    }
  }

  Future<String> downloadAttachment(
    Json attachment, {
    void Function(int done, int total)? onProgress,
  }) async {
    final file = await ensureAttachmentFile(attachment, onProgress: onProgress);
    if (!Platform.isAndroid) return file.path;
    final location = await _files.invokeMethod<String>('exportAttachment', {
      'path': file.path,
      'id': attachment['id'],
      'name': _safeAttachmentName(attachment['name'] as String? ?? '附件'),
      'mime': attachment['mime'] as String? ?? 'application/octet-stream',
      'sha256': attachment['sha256'],
    });
    if (location == null || location.isEmpty) {
      throw const LinkError('无法确认系统下载目录中的附件');
    }
    return location;
  }

  Future<void> openAttachment(Json attachment) async {
    final file = await ensureAttachmentFile(attachment);
    if (!Platform.isAndroid) return;
    await _files.invokeMethod<void>('openAttachment', {
      'path': file.path,
      'mime': attachment['mime'] as String? ?? 'application/octet-stream',
    });
  }

  static Future<bool> _validAttachmentCopy(File file, Json attachment) async {
    try {
      if (!await file.exists() ||
          await file.length() != (attachment['size'] as num).toInt()) {
        return false;
      }
      final digest = await sha256.bind(file.openRead()).first;
      return digest.toString() == attachment['sha256'];
    } catch (_) {
      return false;
    }
  }

  static String _safeAttachmentName(String name) {
    final clean = name.replaceAll(RegExp(r'[/\\]'), '_').trim();
    return clean.isEmpty || clean == '.' || clean == '..' ? '附件' : clean;
  }

  static bool _sameAttachment(Json a, Json b) =>
      a['id'] == b['id'] &&
      a['name'] == b['name'] &&
      a['mime'] == b['mime'] &&
      a['size'] == b['size'] &&
      a['sha256'] == b['sha256'];

  static String _attachmentMime(String name) {
    final lower = name.toLowerCase();
    if (lower.endsWith('.png')) return 'image/png';
    if (lower.endsWith('.jpg') || lower.endsWith('.jpeg')) return 'image/jpeg';
    if (lower.endsWith('.gif')) return 'image/gif';
    if (lower.endsWith('.webp')) return 'image/webp';
    if (lower.endsWith('.txt')) return 'text/plain';
    if (lower.endsWith('.pdf')) return 'application/pdf';
    if (lower.endsWith('.json')) return 'application/json';
    return 'application/octet-stream';
  }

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
        if (workTaskId(reply) case final taskId) 'caseId': taskId,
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
    _channel?.close();
    _channel = null;
    _projectReads.clear();
    _projectSnapshots.clear();
    _dirtyProjects.clear();
    super.dispose();
  }
}
