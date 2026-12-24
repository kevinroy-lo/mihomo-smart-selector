# Node Steward 移动端体验与动效设计

参考来源（2026-12-24 检索）：

- UI/UX Pro Max（`nextlevelbuilder/ui-ux-pro-max-skill`）：可检索的 UX 规则库，强调触控目标、可见焦点、减少动效、表单错误就近提示。
- Impeccable（`pbakaus/impeccable`）：`adapt` 处理屏幕尺寸与设备，`animate` 负责过渡与交互反馈，`harden` 覆盖溢出与边界情况。
- Apple HIG — Accessibility：触控目标 44×44 pt，开启“减弱动效”时减少缩放/位移动画。
- Material 3 — Navigation bar：底部导航 3–5 个目的地，选中项有明确指示。
- Android 无障碍：触控目标至少 48×48 dp。
- WCAG 2.2 SC 2.5.8 Target Size (Minimum)：指针目标至少 24×24 CSS 像素；触摸场景采用更严格的 44px。
- WCAG 2.2 C39：用 `prefers-reduced-motion` 关闭非必要动效。
- WAI-ARIA APG Dialog (Modal) Pattern：Escape 关闭、关闭后焦点回到触发元素。

## 决策

1. **对话框用原生 `<dialog>`（`AppDialog.vue`）**：焦点陷阱、Escape、焦点归还原生具备，避免手写实现遗漏；`showModal()` 让背景 inert，配合 `html.dialog-open` 锁定页面滚动。打开时从中心淡入并轻微上移，`prefers-reduced-motion: reduce` 时动画/过渡时长归零（0s）。
2. **错误就近显示**：抽屉内表单校验与 API 错误显示在表单顶部（`role="alert"`），抽屉打开时不再把错误提示留在被遮住的页面上方；关闭或重新打开抽屉会清空旧错误。
3. **底部导航保持 4 个主入口 + “更多”**：符合 M3 的 3–5 个目的地；“更多”改为底部弹层（原生 dialog），条目为 52px 高的双列按钮，当前页高亮，Escape/点遮罩/选中后关闭。
   - 选中态用中性底色（`color-mix(in srgb, var(--text) 8%, transparent)`）+ 正文色文字 + 加粗，强调色只保留在 5px 小圆点上；不用整块 `--soft`/`--accent` 填充，否则在浅色底上会变成突兀的彩色胶囊。「更多」弹层里的当前页条目同样用中性底与描边。
4. **手机端来源卡片操作带文字**：桌面保留图标按钮（标题 + aria-label），≤760px 改为四等分带文字按钮（最小 44px），降低误触与理解成本。
5. **节点池“复测”是真实动作**：优先用当前筛选策略，其次该节点所属的已启用策略，最后回退 `ALL`；提交批次写 `run-request.json`，有批次执行中时禁用按钮并给出说明。
6. **加载占位**：首次加载时显示 2 张骨架卡片，避免短暂闪现“还没有添加订阅源”的空状态。
7. **页面切换过渡**：订阅源 / 策略测速 / 高可用节点 / 发布四个视图用 `<Transition mode="out-in">`，位移 4–6px、时长 140ms；仅表达“内容已切换”，不阻塞操作。
8. **触感反馈**：按钮按下缩放 0.985、底部导航图标按压缩放、激活项显示小圆点；全部位于 `prefers-reduced-motion: no-preference` 内。

## 兼容性与约束

- 不改变任何后端接口、数据文件与发布链路；复测沿用现有 `POST /api/v1/policies/run`。
- 现有 e2e 依赖的类名与无障碍名称（`.steward-drawer`、`.confirm-card`、`添加订阅`、`保存订阅` 等）保持不变。
- 新增的 `t('关闭面板')` 已补英文词条；`关闭` 在原词表中意为 “Off”，因此不复用。
