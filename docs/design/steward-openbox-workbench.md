# Steward × Open-Box 工作台设计

## 参考采样

Open-Box 自有面板程序属于闭源专有部分；本分支只参考其公开 README/界面说明、可公开截图和实际界面观察，不复制或逆向专有代码。

采样记录（2026-12-18）：`http://192.168.1.50:3036` 从 NAS 侧超时；同一面板实际在 `http://192.168.3.1:3036` 可达，使用保存的 Open-Box 凭据登录后，实际查看“Settings → Subscriptions”页面。

实际观察到的设计要点：

- 设置页使用左侧分组菜单，右侧内容区；订阅管理页顶部是“Subscription sharing”说明与加号操作。
- 订阅是**单列纵向排列的独立宽卡片**，不是多列网格；卡片白底、约 19px 圆角、12px 内边距，视觉上以留白和间距分层。
- 每张卡片左侧显示名称与 `Subscription (healthy/total)` 计数，右侧集中启用/停用、测速、刷新、编辑、删除等**图标操作按钮**；卡片可折叠，展开后显示节点。
- 卡片信息分层：状态/点数、更新时间与自动更新周期、流量与到期信息；禁用或无内核节点时显示明确说明。
- 危险操作使用红色图标；启用状态使用绿色；整体保持低对比度描边和克制的状态色。
- 移动端单列布局，表单字号保持 16px，避免 iOS 聚焦放大。

本分支的订阅源页面按上述结构实现为单列卡片与右上角图标操作；其余工作台继续复用统一设计 token。

## 工作区

| 页面            | 责任                      | 关键交互                                                            |
| --------------- | ------------------------- | ------------------------------------------------------------------- |
| 订阅源          | Steward 管理所有上游链接  | 添加、编辑、更新、启用/停用、删除、搜索、需关注筛选                 |
| 策略测速        | 定义节点验证策略          | 按地区/服务配置保留数、单源上限、每批大小；启动一个手动批次         |
| 高可用节点      | 查看脱敏健康节点池        | 按策略筛选，展示来源、地区、协议、延迟、成功率和最近证据            |
| 发布到 Open-Box | 展示唯一 Steward 发布出口 | 查看有效期、节点数，复制 LAN Open-Box YAML 与 Tailscale Base64 地址 |

原治理、扫描、监控、连通性、节点目录、历史和设置保留，归入高级工具；全部使用现有 shell 和设计 token。

## 数据流

```text
HTTPS Clash/Mihomo 上游
          │
          ▼
  Steward source catalog
          │  每轮刷新/解析
          ▼
  小批次基础与业务探测
          │  policies.json
          ▼
  脱敏 pool.json ───────► 工作台展示
          │
          ▼
  current.json /sub/v1/openbox/<key>
          │
          ▼
  Open-Box 只拉取 Steward 输出，继续负责分流与运行时选路
```

Open-Box 的上游订阅、规则和分流不由这次前端直接修改。Steward 的发布闸门是 `ALL` 策略；业务/地区策略是筛选视图，即使某个视图暂时没有候选，也不会让整份 Open-Box 输出失效。ALL 没有健康节点时发布失败关闭，并移除过期 `current.json`。

## 后端接口

- `GET/POST /api/v1/subscriptions/sources`：保留原 revision 冲突控制和 HTTPS 源校验。
- `GET/PUT /api/v1/policies`：读写 `$STEWARD_FEED_DIR/managed/policies.json`，原子写入，revision 防止并发覆盖。
- `POST /api/v1/policies/run`：提交单一策略批次到 `run-request.json`；feed worker 用同一 Mihomo 探测核心和预算执行。
- `GET /api/v1/pool`：读取 `$STEWARD_FEED_DIR/pool.json`，严格验证公共脱敏字段；不回传 server、port、UUID、密码、原始代理配置或订阅密钥。
- `GET /api/v1/subscriptions/links`：沿用已有鉴权接口生成不可猜测的两端地址；页面只把地址写入剪贴板。

策略字段：`id`、`name`、`region`、`services`、`keep`、`per_source`、`batch_size`、`enabled`。API 强制 `ALL`、范围限制、服务白名单和唯一 ID。没有策略文件时 API 和 worker 使用同一组安全默认策略。

## 验证与回滚

- 新分支：`feat/steward-openbox-redesign`。
- 源码级验证：Go 全量测试、Vue 类型检查、前端单元测试、Python publisher 回归测试、Vite 生产构建。
- 生产配置不在本分支内修改；只部署新二进制/静态资源时，回滚使用上一个 Git commit 和原子替换产物，不覆盖 `/feed` 数据、源配置或订阅密钥。
- 若策略文件损坏，worker 不应把它当成旧配置继续发布；保留上一份有效 `current.json`，通过 API 返回不可用状态，待修复后继续。
