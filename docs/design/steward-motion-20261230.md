# Steward：Signal 交互与动效优化

## 范围与选型

- 日期：2026-12-30，执行：Hermes；用户要求使用 `ui-motion-library-selection` 优化现有 Steward UI 与交互。
- 保持 Signal 深海蓝/冰青及配套浅色主题、五个一级入口和现有后端契约。
- 主运动引擎 `motion-v@2.15.0`，专用数字组件 `@number-flow/vue@0.5.2`，显式 peer `@vueuse/core@15.1.0`。
- 不引入 React-only 库、第二套主运动引擎、粒子或装饰性持续动画；长列表不逐行做布局动画。
- Go 源码、Feed、探测、发布策略、订阅记录、网络配置均未修改。

## 已实现

- 根 `MotionConfig reducedMotion="user"`；页面容器 180ms/5px 轻过渡，不重新挂载 KeepAlive 工作区。减少动态效果开启时控制器停止并落到最终状态。
- 桌面和手机导航使用各自 `layoutId` 的小指示条；选中文字/图标保持中性色，增加 `aria-current`。
- 关键指标 NumberFlow 数字更新，有限数值校验、未知值占位、等宽数字和明确读屏标签；尊重系统减少动态效果。
- 节点对比面板和选择条统一入退场；搜索聚焦、按钮按压、刷新忙态沿用轻量 CSS。
- 订阅选择条提示总数及筛选外数量；搜索清空/空态清筛选；桌面名称链接与键盘可用，复选框键盘事件不触发行跳转。
- 批量刷新按稳定 ID 串行执行，区分等待/请求中/已受理/失败/不存在，展示真实完成数，只重试失败项；运行中不允许重复提交或 Escape 关闭。
- 原生确认弹窗保留焦点归还/关闭逻辑；详情刷新中禁止冲突删除，弹窗错误就近展示。
- ALL 全局测速先确认范围，取消无写请求；明确受理不等于探测或发布完成。刷新文案明确同时提交 Feed 重读请求。

## 验证

1. 本轮修改路径 Prettier、`vue-tsc --noEmit`、前端单测 **10/10**、`git diff --check` 通过。
2. 仓库整体 `format:check` 曾发现原有 `redesign/api.ts`、`redesign/shared.ts` 格式问题，未在本轮无关格式化；不能表述为全仓格式检查通过。
3. 正式 Vite 构建通过；JS `index-BThPpEIX.js`，CSS `index-BmkyQ0Uo.css`，含可正确解压的 gzip。
4. `web/build/signal-motion-check.mjs` 验证正常导航动画、真实数字更新动画、减少动态效果、5页×320/390/1440布局、手机按钮≥44×44、批次确认前零写入、最大写并发1、仅失败项重试、筛选外选择、单行范围、Escape与焦点、节点对比和全局测速确认。仅允许精确的注入502路径作为预期失败，其余浏览器错误为0。
5. 原 `signal-check.mjs` 对正式资源回归通过：局部请求失败与恢复、关注筛选、批次确认/重试、节点对比、删除后旧快照不复活及缺失详情回收。
6. 自包含预览使用合成 fixture，明确模拟操作；验证无外部网络请求，保存390深/浅和1440浅色截图。预览适配器从未进入正式构建。
7. Go 1.27.4-alpine 离线构建 `0.8.2-signal-motion`，Docker `--cpus=1 --memory=2g --memory-swap=2g`，实读 `cpu.max=100000 100000`，`GOMAXPROCS=1`/`-p=1`。二进制检查确实包含本轮JS/CSS，不含预览标记或合成来源。
8. 线上 `signal-live-check.mjs` 通过：本轮资产、真实认证接口、15布局和真实订阅详情，无pageerror/5xx。全部请求只允许GET/HEAD，未实际刷新/删除订阅或提交测速。

## 发布与回退

- 2026-12-30 13:26 UTC+8：仅原子替换 iStoreOS `/opt/steward-subscheckpro/steward-private/node-steward`，只重启 `node-steward-router` 一次。面板healthy，重启计数0、未OOM。
- 发布SHA256：`e4be49b95967fefc7a33620ff638e69cc9cb7c5cdee48aa3809242847a83151a`。
- 旧版0.8.1 SHA256：`b5b6b170b90d6e9d0a23a1834dd3abfd54728f3c4580657185e25d8b1698a75f`。
- 备份：路由 `/opt/steward-subscheckpro/backups/ui-motion-20261230-1320/node-steward.before`，`SHA256SUMS` 已核验。
- Feed和SubsCheckPro容器ID与启动时间未改变；未重启Open-Box或修改Compose。
- 产物/演示/回执：`/vol2/1000/Docker/node-steward/releases/ui-motion-20261230-1320/`，含 `rollback-panel.sh`，仅保留该版本与已存在备份，不做无界自动轮转。
- 回退：先核对当前SHA仍为此版，运行路由侧回滚脚本（脚本含SHA保护与同目录原子替换），只恢复面板；**不得恢复state、publication或探测历史**。回滚路径已编写和语法检查，未实际执行回滚。

知识入口：hermes-wiki `runbooks/node-steward-openbox-governance.md`。
