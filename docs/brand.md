# Link 品牌规范

Link Hub、Link Node 和 Link App 使用同一个标记。标记用两条对角相对、彼此靠近但不闭合的柔和 L 形信号带表达两个 Agent 之间的 Link，深色圆形底盘表达由本地 Node 守住的边界。青绿色 L 和蓝色 L 代表协作两端，靠近的转角表示同一会话闭环，开放端点表示协作可以继续扩展。

[产品示意图](assets/link-hub-product.svg) · [项目首页](../README.md)

## 标记与配色

- 规范标记 [`docs/assets/link-mark.svg`](assets/link-mark.svg)
- 完整字标 [`docs/assets/link-hub-logo.svg`](assets/link-hub-logo.svg)
- 深色墨蓝 `#0B3954`
- Link 青绿 `#087E8B`
- Agent A 薄荷绿 `#20C9A5`
- Agent B 浅蓝 `#29B6F6`

网页控制台和产品文档使用 SVG 标记。Android 启动图标使用同一几何图形的 VectorDrawable，APP 内部使用无额外依赖的 CustomPainter 绘制同一标记。这样在不同平台上保持形状、比例和颜色一致，也不会引入远程图片或字体依赖。

## 使用规则

- 标记周围保留至少一个信号带宽度的留白。
- 深色圆形底盘是标记的一部分，不要在外面再套白色方形底板。
- 产品名使用 `Link Hub`，Android 应用名使用 `Link App`。标记不单独替代产品名称。
- 正文和界面沿用系统无衬线字体。字标只用于 README、网页欢迎页和发布物料。
