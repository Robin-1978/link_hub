import 'package:flutter/material.dart';

import 'identity.dart';
import 'localization.dart';

const ink = Color(0xff16283a);
const teal = Color(0xff006c65);
const muted = Color(0xff526577);
const amber = Color(0xff9b500a);
const mist = Color(0xfff3f6f8);
const pale = Color(0xffdbf4eb);
const assistantSurface = Color(0xfff7fafb);
const userSurface = Color(0xffd9f3ea);
const border = Color(0xffdfe8ec);

ThemeData linkTheme({Brightness brightness = Brightness.light}) {
  final dark = brightness == Brightness.dark;
  final generated = ColorScheme.fromSeed(
    seedColor: teal,
    brightness: brightness,
  );
  final scheme = generated.copyWith(
    primary: dark ? generated.primary : teal,
    onPrimary: dark ? generated.onPrimary : Colors.white,
    secondary: dark ? generated.secondary : teal,
    onSecondary: dark ? generated.onSecondary : Colors.white,
  );
  final canvas = dark ? scheme.surface : mist;
  final card = dark ? scheme.surfaceContainerLow : Colors.white;
  final foreground = scheme.onSurface;
  final outline = dark ? scheme.outlineVariant : border;
  return ThemeData(
    useMaterial3: true,
    brightness: brightness,
    colorScheme: scheme,
    scaffoldBackgroundColor: canvas,
    textTheme: TextTheme(
      headlineMedium: TextStyle(
        color: foreground,
        fontSize: 28,
        fontWeight: FontWeight.w800,
        height: 1.15,
      ),
      titleLarge: TextStyle(
        color: foreground,
        fontSize: 20,
        fontWeight: FontWeight.w700,
      ),
      titleMedium: TextStyle(
        color: foreground,
        fontSize: 16,
        fontWeight: FontWeight.w700,
      ),
      bodyLarge: TextStyle(color: foreground, height: 1.45),
      bodyMedium: TextStyle(color: foreground, height: 1.4),
      labelLarge: TextStyle(fontWeight: FontWeight.w700),
    ),
    appBarTheme: AppBarTheme(
      backgroundColor: canvas,
      surfaceTintColor: Colors.transparent,
      scrolledUnderElevation: 0,
      toolbarHeight: 64,
      titleTextStyle: TextStyle(
        color: foreground,
        fontSize: 21,
        fontWeight: FontWeight.w700,
      ),
    ),
    cardTheme: CardThemeData(
      elevation: 0,
      margin: EdgeInsets.zero,
      color: card,
      shadowColor: dark ? Colors.transparent : const Color(0x120c3540),
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.all(Radius.circular(18)),
        side: BorderSide(color: outline),
      ),
    ),
    dividerTheme: DividerThemeData(color: outline, thickness: 1),
    navigationBarTheme: NavigationBarThemeData(
      backgroundColor: scheme.surfaceContainer,
      indicatorColor: dark ? scheme.secondaryContainer : pale,
      height: 72,
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: scheme.surfaceContainerHighest,
      border: OutlineInputBorder(borderRadius: BorderRadius.circular(16)),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(16),
        borderSide: BorderSide(color: scheme.outlineVariant),
      ),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(16),
        borderSide: BorderSide(color: scheme.primary, width: 2),
      ),
      hintStyle: TextStyle(color: scheme.onSurfaceVariant),
      labelStyle: TextStyle(color: scheme.onSurfaceVariant),
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(minimumSize: const Size(48, 48)),
    ),
    dialogTheme: DialogThemeData(backgroundColor: scheme.surfaceContainerHigh),
    bottomSheetTheme: BottomSheetThemeData(
      backgroundColor: scheme.surfaceContainerLow,
    ),
    popupMenuTheme: PopupMenuThemeData(color: scheme.surfaceContainerHigh),
  );
}

String stamp(DateTime? date) {
  if (date == null) return '尚未同步';
  String two(int n) => '$n'.padLeft(2, '0');
  final clock = '${two(date.hour)}:${two(date.minute)}';
  return DateUtils.isSameDay(date, DateTime.now())
      ? clock
      : '${date.month}/${date.day} $clock';
}

String eventTime(Json event) =>
    stamp(DateTime.fromMillisecondsSinceEpoch(event['createdAt'] * 1000));

const kinds = {
  'message': '消息',
  'question': '追问',
  'evidence': '证据',
  'proposal': '方案',
  'request_task': '任务',
  'waiting_approval': '等待审批',
  'ready': '等待接手',
  'started': '已接手',
  'skipped': '已处理，未回复',
  'blocked': '受阻',
  'result': '结果',
  'canceled': '已取消',
};
const deliveries = {
  'received': '已收到',
  'queued': '排队中',
  'delivered': '已送达',
  'rejected': '被拒收',
  'revoked': '已撤回',
  'expired': '已过期',
  'unknown': '待核对',
};
const paths = {'relay': '中继', 'direct': '直连', 'offline': '离线', 'local': '本机'};

String kindLabel(BuildContext context, Object? value) {
  final key = value is String ? value : '';
  const english = {
    'message': 'Message',
    'question': 'Question',
    'evidence': 'Evidence',
    'proposal': 'Proposal',
    'request_task': 'Task',
    'waiting_approval': 'Awaiting approval',
    'ready': 'Awaiting pickup',
    'started': 'Taken over',
    'skipped': 'Finished without reply',
    'blocked': 'Blocked',
    'result': 'Result',
    'canceled': 'Canceled',
  };
  return tr(context, kinds[key] ?? key, english[key]);
}

String deliveryLabel(BuildContext context, Object? value) {
  final key = value is String ? value : '';
  const english = {
    'received': 'Received',
    'queued': 'Queued',
    'delivered': 'Delivered',
    'rejected': 'Rejected',
    'revoked': 'Revoked',
    'expired': 'Expired',
    'unknown': 'Needs review',
  };
  return tr(context, deliveries[key] ?? '待核对', english[key] ?? 'Needs review');
}

String workTypeLabel(BuildContext context, Object? value) {
  final key = value is String ? value : '';
  const labels = {
    'message': ('消息', 'Message'),
    'input_required': ('需要输入', 'Input needed'),
    'artifact': ('附件', 'Artifact'),
    'task': ('任务', 'Task'),
    'progress': ('进度', 'Progress'),
    'result': ('结果', 'Result'),
    'error': ('异常', 'Error'),
    'cancelled': ('已取消', 'Canceled'),
  };
  final pair = labels[key];
  return tr(context, pair?.$1 ?? key, pair?.$2 ?? key);
}

String workItemLabel(BuildContext context, Json item) {
  final incoming = item['incoming'] == true;
  if (item['verified'] == true) {
    return tr(context, '执行方已验证', 'Verified by runner');
  }
  return switch (item['state']) {
    'blocked' => tr(context, '需要处理', 'Needs attention'),
    'input_required' => tr(context, '等本机答复', 'Local reply needed'),
    'waiting_input' => tr(context, '等对方答复', 'Awaiting peer'),
    'waiting_approval' =>
      incoming
          ? tr(context, '等本机审批', 'Local approval')
          : tr(context, '等对方审批', 'Peer approval'),
    'ready' =>
      incoming
          ? tr(context, '本机待接手', 'Local pickup')
          : tr(context, '对方待接手', 'Peer pickup'),
    'running' =>
      incoming
          ? tr(context, '本机执行中', 'Running here')
          : tr(context, '对方执行中', 'Running on peer'),
    _ => workStateLabel(context, item['state']),
  };
}

String workStateLabel(BuildContext context, Object? value) {
  final key = value is String ? value : '';
  const labels = {
    'input_required': ('等待回复', 'Needs reply'),
    'running': ('进行中', 'Running'),
    'waiting_input': ('等待输入', 'Waiting for input'),
    'waiting_approval': ('等待确认', 'Awaiting approval'),
    'completed': ('已返回结果', 'Result returned'),
    'failed': ('失败', 'Failed'),
    'cancelled': ('已取消', 'Canceled'),
  };
  if (deliveries.containsKey(key)) return deliveryLabel(context, key);
  if (!labels.containsKey(key) && kinds.containsKey(key)) {
    return kindLabel(context, key);
  }
  final pair = labels[key];
  return tr(context, pair?.$1 ?? key, pair?.$2 ?? key);
}

String pathLabel(BuildContext context, Object? value) {
  final key = value is String ? value : '';
  const english = {
    'relay': 'Relay',
    'direct': 'Direct',
    'offline': 'Offline',
    'local': 'Local',
    'Hub 中继': 'Hub relay',
    'P2P 直连': 'P2P direct',
    '离线': 'Offline',
    '本机': 'Local',
  };
  return tr(context, paths[key] ?? key, english[key]);
}

void notice(BuildContext context, Object error) {
  final message = localizedError(context, error);
  ScaffoldMessenger.of(context)
    ..hideCurrentSnackBar()
    ..showSnackBar(SnackBar(content: Text(message)));
}

class PageList extends StatelessWidget {
  const PageList({super.key, required this.children});
  final List<Widget> children;
  @override
  Widget build(BuildContext context) => Align(
    alignment: Alignment.topCenter,
    child: ConstrainedBox(
      constraints: const BoxConstraints(maxWidth: 760),
      child: ListView.separated(
        physics: const AlwaysScrollableScrollPhysics(),
        keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
        padding: const EdgeInsets.fromLTRB(18, 10, 18, 32),
        itemCount: children.length,
        itemBuilder: (_, i) => children[i],
        separatorBuilder: (_, _) => const SizedBox(height: 12),
      ),
    ),
  );
}

class BadgeText extends StatelessWidget {
  const BadgeText(this.label, {super.key, this.color = teal});
  final String label;
  final Color color;
  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final badgeColor = color == teal
        ? scheme.primary
        : color == amber
        ? scheme.tertiary
        : color;
    return Container(
      decoration: BoxDecoration(
        color: badgeColor.withValues(alpha: .1),
        borderRadius: BorderRadius.circular(8),
      ),
      padding: const EdgeInsets.symmetric(vertical: 4, horizontal: 8),
      child: Text(
        label,
        style: TextStyle(
          color: badgeColor,
          fontSize: 12,
          fontWeight: FontWeight.w600,
        ),
      ),
    );
  }
}

class StatusPill extends StatelessWidget {
  const StatusPill(
    this.label, {
    super.key,
    this.color = teal,
    this.icon = Icons.circle,
  });
  final String label;
  final Color color;
  final IconData icon;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final pillColor = color == teal
        ? scheme.primary
        : color == amber
        ? scheme.tertiary
        : color;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 6),
      decoration: BoxDecoration(
        color: pillColor.withValues(alpha: .09),
        borderRadius: BorderRadius.circular(999),
        border: Border.all(color: pillColor.withValues(alpha: .16)),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 10, color: pillColor),
          const SizedBox(width: 5),
          Text(
            label,
            style: TextStyle(
              color: pillColor,
              fontSize: 12,
              fontWeight: FontWeight.w700,
            ),
          ),
        ],
      ),
    );
  }
}

class StatusBanner extends StatelessWidget {
  const StatusBanner(
    this.text, {
    super.key,
    this.color = amber,
    this.icon = Icons.info_outline_rounded,
  });
  final String text;
  final Color color;
  final IconData icon;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final bannerColor = color == teal
        ? scheme.primary
        : color == amber
        ? scheme.tertiary
        : color;
    return Card(
      color: bannerColor.withValues(alpha: .07),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(icon, size: 20, color: bannerColor),
            const SizedBox(width: 10),
            Expanded(
              child: Text(
                text,
                style: TextStyle(color: bannerColor, height: 1.4),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class Section extends StatelessWidget {
  const Section(this.title, {super.key, this.english});
  final String title;
  final String? english;
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(top: 8),
    child: Text(
      tr(context, title, english),
      style: TextStyle(
        color: Theme.of(context).colorScheme.onSurface,
        fontSize: 16,
        fontWeight: FontWeight.w700,
      ),
    ),
  );
}

class Hint extends StatelessWidget {
  const Hint(this.icon, this.title, this.description, {super.key});
  final IconData icon;
  final String title, description;
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 38, horizontal: 18),
    child: Column(
      children: [
        Icon(icon, color: teal, size: 42),
        const SizedBox(height: 16),
        Text(
          title,
          textAlign: TextAlign.center,
          style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700),
        ),
        const SizedBox(height: 8),
        Text(
          description,
          textAlign: TextAlign.center,
          style: TextStyle(
            color: Theme.of(context).colorScheme.onSurfaceVariant,
            height: 1.55,
          ),
        ),
      ],
    ),
  );
}

class Fingerprint extends StatelessWidget {
  const Fingerprint(this.title, this.value, {super.key});
  final String title, value;
  @override
  Widget build(BuildContext context) => Card(
    child: Padding(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            title,
            style: TextStyle(
              color: Theme.of(context).colorScheme.onSurfaceVariant,
              fontWeight: FontWeight.w600,
            ),
          ),
          const SizedBox(height: 8),
          SelectableText(
            [
              for (var i = 0; i < value.length; i += 24)
                value.substring(i, (i + 23).clamp(0, value.length)),
            ].join('\n'),
            style: TextStyle(
              fontFamily: 'monospace',
              fontSize: 16,
              color: Theme.of(context).colorScheme.onSurface,
              height: 1.6,
            ),
          ),
        ],
      ),
    ),
  );
}
