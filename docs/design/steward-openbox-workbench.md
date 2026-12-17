# Steward × Open-Box 工作台设计

## 参考采样

Open-Box 自有面板程序属于闭源专有部分；本分支只参考其公开 README/界面说明与可公开截图，不复制或逆向专有代码。真实面板通过浏览器确认了登录页与访问路径，但自动化会话未能完成登录，**未声称已实测认证后的订阅管理页面**。

设计要点（来源：README「订阅管理」与「手机上打开面板」说明，以及登录页布局）：

- 页面以一个清楚的当前工作区为中心，设置分组和常用操作就地呈现。
- 订阅以独立对象卡片管理，配置、检测和发布结果分别呈现；分享区域可展开/收起，支持复制、刷新和启停。
- 新增和编辑采用贴底抽屉；抽屉内容独立滚动，底部固定取消/保存。
- 抽屉用紧凑分段组织“订阅 / 规则 / 高级”层级。
- 细描边、圆角、暗色蓝灰组件表面；绿色表示启用或成功，危险操作使用红色文字。
- 移动端单列/两列布局，底部悬浮胶囊导航；抽屉占满宽度并贴底，表单字号保持 16px，避免 iOS 聚焦放大。

## 工作区

| 页面 | 责任 | 关键交互 |
| --- | --- | --- |
| 订阅源 | Steward 管理所有上游链接 | 添加、编辑、更新、启用/停用、删除、搜索、需关注筛选 |
| 策略测速 | 定义节点验证策略 | 按地区/服务配置保留数、单源上限、每批大小；启动一个手动批次 |
| 高可用节点 | 查看脱敏健康节点池 | 按策略筛选，展示来源、地区、协议、延迟、成功率和最近证据 |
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
