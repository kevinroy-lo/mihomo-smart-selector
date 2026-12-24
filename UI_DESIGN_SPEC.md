# Node Steward UI 设计规范（参考 3.1 Open-Box 面板语言）

目标：统一、克制、偏“高级工具”观感。参考 Open-Box 的浅灰底 + 白色细边框卡片 + 少量强调色 + 大圆角，
但不要照搬其绿色主按钮；主操作使用深墨色，状态色只用于状态。

## 设计 token（已在 themes.css / style.css 定义，直接用变量）

- 背景 `--bg` #f4f5f7；卡片 `--surface` #fff；弱底 `--surface-muted` #f7f8fa；分隔线 `--line` #e3e6eb
- 文本 `--text` #2b3440；次要 `--muted` #6b7480；柔和底 `--soft` #eef1f4
- 主操作 `--primary` #232f3b（hover #35424f，文字 `--on-primary` #fff）
- 强调/品牌 `--accent` #2f6f58（仅用于选中指示、链接、焦点环）
- 状态：健康 `--green`、警告 `--warning`、危险 `--red`、信息 `--info`（沿用现有变量）
- 圆角：卡片 `--radius-lg` 18px；控件 `--radius-sm` 10px；标签/胶囊 `--radius-pill`
- 阴影：最多 `--shadow-soft`；不要大面积投影
- 字体：沿用 Geist + PingFang SC；数字用 `font-variant-numeric: tabular-nums`

## 排版

- 页面标题 24px/600，副标题 13px `--muted`
- 卡片标题 15px/600；卡片内说明 13px `--muted`
- 指标数字 30px/600，单位 12px `--muted`
- 表格表头 12px/500 `--muted`，行高 44px，行分隔 `--line`

## 组件

- 按钮：高 40px，圆角 10px，边框 `--control-border`；主按钮 `.primary` 用 `--primary`；危险操作才用红
- 输入框/下拉：高 40px，圆角 10px，聚焦环 `0 0 0 3px color-mix(in srgb, var(--accent) 25%, transparent)`
- 卡片：白底、1px `--line`、18px 圆角、内边距 20–24px；不要嵌套卡片
- 标签：胶囊，12px，底色为对应状态色的 10% 透明，文字为该状态色
- 标签页：底部 2px 指示条用 `--accent`，未选中文字 `--muted`
- 侧栏：宽 232px，白底，右 1px 边框；导航项高 40px、圆角 10px，选中为 `--soft` 底 + `--text` 文字 + 左侧 3px `--accent`
- 空状态：图标 + 一句说明 + 一个主操作，居中，不要大片空白

## 一致性要求

- 所有页面（治理/扫描/监控/连通性/节点目录/历史/设置）使用同一套卡片、按钮、表格、标签样式
- 页面顶部结构统一：标题 + 一句说明 + 右侧操作区
- 不允许各页面自造颜色；只允许使用 token
- 深浅色主题都要成立（`data-theme='dark'`）

## 移动端

- 375px 无横向滚动；卡片单列；按钮最小 44px 高；表格可横向滚动但外层不撑破视口
- 底部导航 4 个主入口 + 「更多」弹层；弹层是原生 `<dialog>` 底部抽屉，条目 ≥ 52px 高
- 表单错误显示在抽屉内（`role="alert"`），不要留在被遮住的页面上方
- 图标按钮在 ≤760px 时补文字标签，四个来源操作等分一行
- 所有非必要动效放在 `@media (prefers-reduced-motion: no-preference)` 内，减弱动效时过渡时长归零
- 对话框统一使用 `AppDialog.vue`（原生 dialog：焦点陷阱、Escape、焦点归还、滚动锁定）

详见 `docs/design/steward-mobile-experience.md`。
