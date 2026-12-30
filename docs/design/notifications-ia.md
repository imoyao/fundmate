# 站内消息：四层信息架构与可继承的消息契约

- 日期：2026-12-14
- 分支：`feat/notification-ia`，基线 `dev@5d49ac472`
- 范围：站内消息（`notifications` 表）的**呈现层与契约**重做。不改表结构、不新增迁移。
- 上游反馈：2026-12-14 用户三次反馈（首页横幅展开正文、铃铛 hover 叠全文、58 条未读读不完）

---

## 0. 关键结论（先看这张表）

| # | 问题 | 结论 | 一句话理由 |
|---|---|---|---|
| 1 | 首页横幅要不要就地展开正文 | **不要**。首页只有一行状态，永不展开 | 正文属于详情层，铺在首屏会把「你已记账 N 天」挤到第二屏 |
| 2 | 消息详情做成双栏面板吗 | **不做**。详情 = 落地页本身 | 消息正文说的就是「去策略配置看状态」，正文与现场是同一件事，再排一次版只是多一层 |
| 3 | 已读由谁触发 | **系统推断为主**：打开详情 / 到达现场；手动勾选只用于清理 | 已读是副作用，不是任务。把它做成任务，58 条就是 58 次点击 |
| 4 | 要不要按重要等级分区 | **不分区**。等级只当「曝光预算」 | 现在 5 个按来源分的 Tab 已证明分区维度选错就找不到东西；分区只留「待办 / 提醒 / 归档」 |
| 5 | 一条消息没有落地页怎么办 | **拒发**（`emit_many` 直接抛错） | 没有可去的地方 = 没有可做的事 = 它只会在未读里等着被点掉 |
| 6 | 新增一种消息要不要改前端 | **不要**。注册表加一行即可 | 见 §3，这是本次的核心目标 |
| 7 | 折叠与过期要不要写库 | **不写库**。查询时派生 | 家庭级数据量在几十条量级，派生省掉一次迁移与一套后台任务 |

---

## 1. 问题陈述（均有代码位置）

| 现象 | 位置 | 根因 |
|---|---|---|
| 首页首屏一大块正文 | `views/welcome/components/WelcomeGreeting.vue` 的 `expanded` 展开区 | 「查看」被实现成就地展开 `body`（后端上限 500 字） |
| 鼠标悬停后消息叠消息 | `layout/components/lay-notice/components/NoticeItem.vue` 两个 `el-tooltip` | 列表已 `line-clamp: 2` 显示正文，tooltip 再弹一次完整 `body`，同段话出现两遍并盖住下面三条 |
| 58 条未读读不完 | `services/strategy_engine/signal_alerts.py` | 每标的每次跃迁写 1 条 P1，`dedup_key` 按天去重、跨日不聚合，且无过期 |
| 消息盒里不能单条已读 | `lay-notice/index.vue` 的 `onRead` | 「标已读」与「跳转」焊在同一 handler，想做前者必然触发后者 |
| 红点 58、列表 50 | `lay-notice/index.vue` 的 `LIST_LIMIT = 50` | 红点与列表两个口径，用户不再信任任何数字 |
| 点了没反应 | `lay-notice/deeplink.ts` 的 `return null` 分支 | `system` / `watchlist` 无落点，只标已读、无反馈 |
| 近期动态是死数据 | `views/welcome/composables/useWelcomeData.ts` 的 `homeFeed` | 由 summary / xirr / temperature 拼的当前值快照：无时间、不可点、不会消失 |

---

## 2. 四层架构

| 层 | 位置 | 只做一件事 | 密度 | 已读 |
|---|---|---|---|---|
| L0 | 首页 `WelcomeGreeting` | 一行状态；只露 P0 与待办 | 单行 28px | 不涉及 |
| L1 | 铃铛浮层 `lay-notice` | 6 条摘要 + 底部两个出口 | 52px/条 | 不涉及 |
| L2 | `/notifications` 单栏页 | 全量列表 + 待办/提醒/归档 分段 | 单栏 720px | 行内勾选、批量 |
| L3 | 落地页（策略配置/对账/自选/分析） | 事情本身 | — | 到达即已读 |

**L3 是详情。** 因此不存在「详情面板」「右侧抽屉」这一层，也不存在「下拉才看得到详情」的问题：
点一条就是离开这个列表。

---

## 3. 消息契约：`MessageSpec`

`source_type` 从「自由字符串」升级为**注册表主键**。新增一种消息 = 在
`backend/app/core/message_specs.py` 的 `MESSAGE_SPECS` 加一条，前端零改动。

```python
@dataclass(frozen=True)
class MessageSpec:
    source_type: NotificationSourceType
    category: NotificationCategory
    kind: Literal['todo', 'fyi']          # todo 不进批量已读
    level: str                             # 默认级别 P0/P1/P2
    action_label: str                      # 落地页按钮文案
    action_path: Callable[[str | None], str | None]   # 返回 None 即拒发
    collapse_key: Callable[[str | None], str]         # 同键只留最新一条
    ttl_days: int | None                   # None = 永不过期
```

**落点只由 `source_key` 派生，不落库**；因此改落点只改这张表，历史行自动跟随。
正文摘要不新增字段：列表取 `body` 首句（`line-clamp: 1`），全文只在落地页出现。

### 3.1 八个 `source_type` 的填表（与 `MESSAGE_SPECS` 逐行一致）

| source_type | kind | level | action_label | action_path | collapse_key | ttl |
|---|---|---|---|---|---|---|
| `strategy_signal` | fyi | P1 | 去策略配置 | `/asset/strategies?symbol=&strategy=` | `symbol:strategy` | 7 |
| `allocation_deviation` | fyi | P1 | 去策略配置 | `/asset/strategies?symbol=` | `symbol` | 7 |
| `thermometer_shift` | fyi | P2 | 看市场温度 | `/explore?view=detail` | `global` | 3 |
| `watchlist_alert` | fyi | P1 | 看详情 | 详情页 + 区块锚点（见下）；品类未知兜底 `/watchlist` | `symbol` | 7 |
| `advisor_rebalance` | todo | P0 | 去组合详情 | `/portfolio/<code>?section=advisor-adjusts` | 组合 code（一组合一条） | None |
| `dividend_tax_pending` | todo | P0 | 去对账中心 | `/investment/reconcile-workbench` | `symbol` | None |
| `dividend_tax_suspect` | todo | P0 | 去对账中心 | `/investment/reconcile-workbench` | `symbol` | None |
| `periodic_report` | fyi | P2 | 看报告 | `/analysis` | `period` | 30 |

> 对账中心当前**不读 query**，所以路径不带 `?focus=`：带了也定位不到，那是假落点
> （"跳过去找不到那一条"比不跳更糟）。要给它们定位能力时，先让页面读参数，再来本表
> 加查询串——顺序不能反。
>
> `watchlist_alert` 的落点由 `notification_context.watchlist_alert_path` 在 enrich 时按
> `identity.asset_type` + `rule.alert_type` 补全：回撤（基金 `?section=performance`，其余
> `?section=trend`）、持有收益率（`?section=position`）、到价/单日涨跌（`?section=trend`）。
> 锚点复用产品详情页 `usePageNav` 的 `?section=` 深链（策略信号 `?section=signal` 同通道）。
> `advisor_rebalance` 自 2026-12-28 起一组合一条（此前一天一条聚合，多组合只能退自选页）。

### 3.2 三处强制点

1. **导入期校验**：`MESSAGE_SPECS` 必须覆盖 `NotificationSourceType` 全部取值，漏一个就在 import 时
   抛 `RuntimeError`（"加消息类型必须同时声明契约"）。
2. **写入口校验**：`emit_many` 先过 `validate_candidates`——`source_type` 未登记、`category`
   与注册表分叉、**构造不出落地页**，一律拒发（丢弃并记 `error` 日志）。
   不抛异常是有意的：它在导入编排 / 每日调度 / 请求路径上都会被调用，抛错会让一次措辞失误
   连累已完成的业务动作。
3. **契约测试**（`tests/core/test_notification_categories.py`）：枚举覆盖、两表 category 一致、
   每个 spec 都有非空 `action_label` 与可构造的落地页、待办清单与注册表一致。
   这四条是"新增消息不需要重新设计"的机器化保证——改漏了 CI 直接红。

### 3.3 新增一种消息的填空清单

写在 `docs/spec/`，作者照着填，不需要再来问设计：

1. 它是 `todo` 还是 `fyi`？（用户看完要不要动手）
2. 动手的话去哪？（`action_path` 填不出 ⇒ 这条不该发）
3. 同一件事反复发生怎么折叠？（`collapse_key`）
4. 标题主体取名称还是 `名称（代码）`？（见 §6）
5. 多久后没意义？（`ttl_days`，不填 = 永久）

填完五行，标题、摘要、按钮文案、红点归属、批量行为、过期策略全部自动继承。

---

## 4. 已读：三个入口，零个「标记」

| 入口 | 触发条件 | 是否 toast | 适用 |
|---|---|---|---|
| 打开详情 | 在 `/notifications` 展开一条，停留 300ms | 否 | 全部 |
| 到达现场 | 落地页数据渲染成功后回调（`?from=notification&nid=`） | 否 | fyi |
| 行内勾选 | hover 出现 `✓`，可单选可批量 | 是（一行轻提示） | 全部 |

**待办（`kind='todo'`）不参与「全部标为已读」。** 它的终态不是「已读」，是「处理完」：
业务数据变了它自动不再产生。批量入口的文案必须把两件事分开写：
「清掉 7 条提醒。2 件事待办不会被动。」

界面上**不出现「已读」二字**：未读只有两处表征——标题前的圆点、标题的 `--text-primary`；
已读则是圆点消失 + 标题降到 `--text-secondary`。

---

## 5. 折叠与过期（不写库，查询时派生）

1. **折叠**：同 `collapse_key` 只返回最新一条，附 `collapse_count`。列表摘要位写
   「上次跃迁 12-09，已折叠 3 次」。原因：`dedup_key` 按天去重，同一标的反复穿越均线会攒出几十条。
   折叠键**带 `is_read`**：否则「同标的 12-10 未读、12-11 已读」会被并成一条已读，未读凭空消失。
   待办（`kind='todo'`）不折叠——合并会藏掉其中一件。
2. **过期**：`now - created_at > ttl_days` 的不计入未读、不进浮层与首页，只在「归档」分段可见。
   语义即「过期自动归档」，不需要写库、不需要定时任务。
3. **未读口径唯一**：红点、分段数字、列表条数全部来自同一个 `unread_count`（已扣掉过期与折叠）。
   三段数字由 `presenter.segment_counts` 一次算出，前端不在本地 `filter`——本地算的是「当前这一页」。

> 58 条在一次折叠 + 一次过期之后，实测口径预期降到个位数。这不是「以后会变好」，是这两个规则**直接**让它变小。

---

## 6. 标题里的名称与代码

标题是给人扫的，代码是给人核的，混在一起每条都变长。

| 条件 | 标题形态 | 例 |
|---|---|---|
| 名称 ≥ 4 字 | 只放名称 | `交银优择 C 跌破长期线` |
| 名称缺失 / < 4 字 | `名称（代码）` | `纳指（513100）跌破长期线` |
| 任意 | 代码常驻正文（序列化时拼进 `body`，摘要行可见） | `净值 3.8228 低于 60 日线 4.5282 · 519690` |

规则实现在 `message_specs.subject_label(name, symbol)`，由生产方拼标题时调用
（当前唯一调用方是 `signal_alerts.build_signal_message`）。代码不新增字段：
`source_key` 已是 `symbol:strategy`，`symbol` 即代码。

---

## 7. 布局规格

### 7.1 L0 首页一行

- 高 28px，`--text-label`，`--text-secondary`，单行 `nowrap` + 省略。
- 三态：`2 件事等你处理 ›` / `1 条新提醒 ·<标题> ›` / **不渲染**（全清）。
- 从不渲染 `body`，从不出现「你有 58 条未读」。
- 整行可点 → `/notifications?focus=<id>`。

### 7.2 L1 铃铛浮层

- 面板宽 380（`below("sm")` 时 320）。
- 条目两行 52px：标题 13px/500 单行省略；摘要 12px 单行省略；右侧时间 11px `--text-tertiary-ink`。
- **删除**两个 `el-tooltip` 与 `hoverTitle` / `hoverDescription`（含往 `body` 插临时 `span` 量宽度的写法）。
  标题保留原生 `title` 属性：浏览器原生 tooltip 单行、不叠卡片。
- 分段控件（待办 / 提醒 / 归档）替代 5 个来源 Tab。
- 底部工具行：左 `全部已读 N`（ghost，Popconfirm 拆分文案），右 `查看全部 ›`。
  顶部标题右侧不再放该按钮。

### 7.3 L2 `/notifications`

- 单栏 `max-width: 720px`，无右侧面板。
- 行：两行（标题 16px / 行高 1.5 + 摘要 14px 最多两行），最小高度 88px，内边距 16px；
  hover 右侧浮出 `✓ 标为已读`（触屏无 hover 时常驻可见，否则按钮永远点不到）。
  **没有 `↺ 标为未读` 与 `⋯`**（2026-12-18 修正）：后端只有 `PATCH <id>/read/`，
  没有标未读端点，做成本地假装会在刷新后回滚；`⋯` 点开没有菜单，是假控件。
  详见 `strategy-diagnosis-in-notifications.md` §4.5。
- 选中行左侧 2px `--brand-700` 竖条 + `--bg-soft`。
- `?focus=<id>` 进入时滚动定位并高亮 1.2s。
- 页头下方、分段控件之前是「当前策略信号」区块（实时只读，不参与分段计数）——
  见 `strategy-diagnosis-in-notifications.md` §4.1。
- **行内删除（2026-12-19）**：提醒行右侧除 `✓ 标为已读` 外有 `删除`；点击在原行下方
  展开确认条（不弹窗、手机可用），确认条默认只删消息、**不默认删规则**：
  - 自选提醒展示「这条消息来自：{规则说明}」，勾选框默认**未勾选**；勾选后主按钮才变成
    「删除并关闭提醒」，先调 `POST /api/notifications/<id>/stop-rule/` 再删消息；
  - 规则已关闭 / 无可停用规则时不给勾选框，只显示「该提醒规则已关闭」；
  - 持仓产品勾选关闭时在确认条内提示「你还持有该产品，建议继续关注」，提供
    「保留提醒」与「仍要关闭并删除」；
  - 单标的到价 / 持有收益率规则：关闭 = 删除规则行；单标的幅度规则：关闭 = 停用（不删行，
    否则退回家庭默认继续提醒）；家庭默认触发的幅度提醒：关闭 = 给该标的写停用覆盖行，
    不动家庭默认、不影响其他自选；
  - 折叠组：确认文案写明「同组已折叠的 n 条原始记录会一并删除」，后端按折叠键 + 已读态
    删除整组；
  - 待办不可删除（无删除入口，后端同样 422）；删消息不触碰规则，关闭规则是独立显式动作。
- **归档清理**：归档段顶部显示「清空归档 N」，二次确认后调
  `POST /api/notifications/clear-archive/`，仅删已读 / 过期提醒，待办与未读提醒不动。
  已读 / 过期提醒超过 90 天由 `watchlist_alert` 日跑 job 自动清理
  （`services/notification/notification_retention.py`），待办与未读未过期提醒一律保留。

---

## 8. 文案全表

| 场景 | 文案 |
|---|---|
| 首页有待办 | `2 件事等你处理` |
| 首页有 fyi | `1 条新提醒 · {title}` |
| 浮层空态（某分段） | `暂无待办` / `暂无提醒` / `暂无归档` |
| 批量按钮 | `全部已读 {n}` |
| 批量确认 | `清掉 {n} 条提醒。{m} 件事待办不会被动。`（m=0 时省略后半句） |
| 无落地页（理论不可达，防御分支） | 不应出现；出现即视为契约违例，日志告警 |
| 折叠后缀 | `已折叠 {n} 次` |
| 已读回执 | `已标为已读` |
| 删除确认问题 | `删除这条消息？`（折叠组：`删除这条消息？同组已折叠的 {n} 条原始记录会一并删除。`） |
| 删除规则说明 | `这条消息来自：{规则说明}` / 已关闭：`该提醒规则已关闭` |
| 删除主按钮 | `删除消息` → 勾选后 `删除并关闭提醒`（持仓：`仍要关闭并删除`） |
| 持仓提醒 | `你还持有该产品，建议继续关注` + `保留提醒` |
| 删除回执 | `已删除消息` / `已删除消息并关闭提醒` |
| 清空归档 | `清空归档 {n}`；确认：`清空 {n} 条已读 / 过期提醒？待办与未读提醒不会被动。`；回执：`已清空归档` |

---

## 9. 判据

### 9.1 后端单测

| 用例 | 判据 |
|---|---|
| 未注册 source_type | `emit_many` 抛 `ValueError`，且**未写入任何行** |
| `action_path` 返回 None | 同上 |
| 折叠 | 同 `collapse_key` 三条 → 列表 1 条且 `collapse_count == 3` |
| 过期 | `ttl_days=7` 的第 8 天 → 不计入 `unread_count`、不在 `items` |
| 待办批量 | `mark_all_read` 后 todo 仍计未读（或不被标记） |
| 取名 | 名称 < 4 字 → 标题含 `（代码）` |
| 删除消息 | 按 `collapse_key + is_read` 删整组；删消息不触碰规则；待办 422；越权 404 |
| 关闭规则 | 到价/持有收益率删规则行；幅度单标的停用；家庭默认写停用覆盖行且不占配额 |
| 清空归档 | 仅删已读/过期提醒；待办、未读提醒、其他家庭保留 |
| 归档保留期 | 超过 90 天的已读/过期提醒由日跑 job 清理；待办、未读未过期保留 |

### 9.2 前端 / e2e

- 首页：`body` 文本**不出现**在首屏 DOM（断言 `page.locator('text=不是买卖建议').count() === 0`，负向判据）。
- 浮层：hover 条目不产生任何新增浮层节点（`document.querySelectorAll('.el-popper:not([style*="display: none"])')` 数量不增）。
- 单条已读：点击 `✓` 后圆点消失，且 **URL 未变化**（证明已读与跳转已解耦）。
- 落地页回写：带 `?from=notification&nid=<id>` 打开策略页 → 该条变已读。

---

## 10. 落地顺序与不做的事

1. 后端注册表 + presenter + emit 校验 + 视图四要素（本次）
2. 前端删 tooltip / 浮层底部工具行 / 首页一行 / `/notifications` 页（本次）
3. 待办卡（`/api/todos/` 聚合）替换「近期动态」——**本次不做**，另行开卡。
   2026-12-18 补充：「近期动态」已先由 `strategy-diagnosis-in-notifications.md` 换成
   **实时策略信号**（不是待办卡）；待办聚合仍是独立议题。
4. 站外推送（#508）——不在本设计范围

**明确不做**：改 `notifications` 表结构；新增迁移；把详情做成双栏工作台；按等级分区；
给待办加「已读」（它只有「处理完」和「稍后」两种）。

---

## 11. 站内提醒（应用内弹窗）与消息设置中心（2026-12-18，源 CNB #1684）  <!-- cross-repo-ref-allow -->

> 用户 2026-12-18 拍板：**不做站外推送**（#508 保持未做），只做站内 —— 消息触发后页面上
> 能给出提醒，并且有一个设置中心。范围是**外部端（web）**，不是 APP。

### 11.1 做什么

| 层 | 位置 | 做什么 |
|---|---|---|
| 轮询 | `composables/useNotificationPush.ts`（挂在 `layout/index.vue`，全站一份） | 每 N 秒调 `GET /api/notifications/?unread_only=1&limit=20`，新到的未读弹 `ElNotification` 一条（最多 3 条/轮），点弹窗进 `/notifications` |
| 判据 | `utils/notificationPush.ts`（纯函数） | 已读 / 已过期 / 已弹过 / 静音类别 一律不弹；顺序与首页横栏同口径（P0→P2、同级新者先） |
| 设置中心 | `/settings/notifications`（`views/notifications/settings/index.vue`） | 弹窗总开关 / 静音哪些类别 / 查看频率三档（30 秒 / 1 分钟 / 5 分钟） |
| 入口 | 消息中心页签「通知设置」（2026-12-19 统一 shell，见 §13）+ 提醒规则页「通知设置」按钮 | hidden 路由，**不新增顶级菜单**（`routeRankGuard` 钉死了侧边栏结构） |

**偏好存云端 `user_preferences`**（键 `notification-push-prefs`，登记在 `api/preferenceKeys.ts`）：
零新表、零迁移，与既有四处偏好共用 `useSyncedPreference` 骨架（本地先行 + 云端择新）。
「已弹过哪些 id」记本地 `localStorage`（`notification-push-seen`）——它记的是「这台设备弹过没」，
不是用户偏好，不上云。

### 11.2 三条刻意的边界

1. **只在页面开着时提醒**：轮询依赖页面前台运行；关掉页面后不补发。这是站内提醒的物理边界，
   不是遗漏 —— 要离线也提醒就得走 #508 站外推送。
2. **首次运行不补弹历史积压**：本地无「已弹记录」时，把当前未读记为已见并直接返回 ——
   否则一进站就把几十条存量未读全弹一遍，那是噪音。
3. **弹窗文案不改写**：标题/摘要直接取后端产出（`notificationDisplay.toListItem` 的同一套摘要口径），
   不在前端重拼话术（合规口径仍然后端单一来源）。

### 11.3 判据

| 用例 | 判据 |
|---|---|
| 弹哪条 | `frontend/src/utils/__tests__/notificationPush.spec.ts`（已读/过期/已弹/静音四类不弹 + 排序截断） |
| 偏好归一化 | 同上（脏值丢弃、缺字段回默认、重复去重） |
| 接线 | `frontend/src/composables/__tests__/notificationPushWiring.spec.ts`（Layout 真调了 `useNotificationPush()` / 设置页路由有人指向 / 偏好键走登记常量 / `ElNotification(` 全仓单一实现） |

### 11.4 明确不做

- **站外推送**（APP / 微信 / 邮件）：#508，仍不做；
- **不新增后端端点**：复用既有 `GET /api/notifications/`（未读口径与消息盒同源，不另算一套）；
- **不新增通知类别**：静音按既有 `NotificationCategory` 五档，不另造分类。

## 12. 提醒中心（统一管理与配置，源 CNB #1684）

> 用户 2026-12-18：「配置价格提醒消息的入口我没有看到啊，没有配置中心吗？」
> 「当然要做了。需要可以统一管理和配置。UI 做精致一点。遵循 design.md 的设计规范。」
> 这条是 §11 的续篇：§11 做的是「消息怎么提醒我（弹窗）」；本节做的是
> 「提醒什么（阈值）」的统一入口 —— 两件事刻意分开，互不吞并。

### 12.1 补的是哪一块缺口

| 层 | 此前 | 现在（本节） |
|---|---|---|
| 家庭默认（`watchlist_alert_settings`） | 藏在「打开某只标的抽屉 → 默认设置」里，要走到一只标的才能改全局 | 提醒中心页顶「默认设置」区，**一页直接改** |
| 逐标的规则（`watchlist_alerts`） | 只能一只只进抽屉设 | 同一页列出**已设提醒的标的**（默认只看它们，可切「全部自选」），逐只展开就地设 |
| 「距现价多远」 | 界面只显示绝对价 | 每条生效规则下方一句距离（到价 / 跌幅 / 回撤三类口径分写） |
| 扫描触发 | 只挂 `GET /api/watchlist/alerts/`（前端零调用方）⇒ **配了也不会响** | 新增 `watchlist_alert` 日跑 job，`_JOB_TEMPLATES` / `REST_DAY_JOB_NAMES` / 执行计划 / 编排器四处登记 |
| 展示名 | `item.name or item.symbol` ⇒ 快照缺失时界面甩编码 | 走全仓唯一口径 `services/display_names`（快照优先 → 反查链 → symbol），一览 / 抽屉 / 扫描文案三处同口径 |
| 添加入口 | 只能走到某只标的才能设 | 「添加预警」：自选页签 + 全市场搜索（`useAssetSearch`），全市场标的先入自选再设规则 |
| 条数上限 | 无 | 免费 10 条 / 付费不限（`services/alerts/quota.py`，付费判据 = `entitlements` 任一 granted，与 `paywall_required` 同源） |

### 12.2 两处刻意的边界

1. **不新增顶级菜单**：`routeRankGuard.spec.ts` 把侧边栏可见项逐个钉死。提醒中心是
   `showLink: false` 的 hidden 路由 `/asset/alert-center`，入口在自选页头部右侧的
   「提醒中心」文字次级按钮（32px plain，与「管理」同型）与抽屉的提醒区块。
2. **一览端点只读**：`GET /api/watchlist/alerts/overview/` **不扫描、不写库**。
   扫描交给 `watchlist_alert` job（每日 22:20，晚于净值 21:30 / 现价 22:15）；
   页面加载不该触发写 —— 这是与既有 `/alerts/`「读时顺带扫描」那条路径的分工。
3. **列表默认「已设提醒」**（用户 2026-12-19）：「全部自选」500 只铺开时，真正在盯的
   那 4 条会被淹没，用户第一眼见到的像是「没有入口」。全部自选是一档可切的视图。
4. **配额只在新增一行时消耗**：覆盖既有规则（改阈值）是 PATCH/POST 同一行，不增条数；
   停用的规则**仍占额度**（否则「关掉再新增」能绕过上限）。超限返 429 + `error_code=3006`，
   前端要据它渲染「去开通」而不是「保存失败」。

### 12.3 判据

| 判据 | 用例 |
|---|---|
| 距离文案 / 方向 / 边界（无现价 null、已触及、已越过）；身份徽标 + 兜底、额度三档（三轮新增 16 例） | `frontend/src/views/asset/alert-center/__tests__/alertCenterModel.spec.ts`（38 例） |
| 接线（路由 hidden、自选页**带文字**入口、消息中心/铃铛入口、抽屉入口、走只读 overview、默认只看已设提醒、添加预警双来源、配额纯函数、页面渲染距离；三轮新增：满额不静默置灰、消息中心页头是描边按钮、多选 + 全选 + 计数、徽标兜底、未设提醒短标签；复核轮新增：全选半选态、满额口径只有一处，共 16 例） | `.../alertCenterWiring.spec.ts`（16 例） |
| 多选状态（去重 / 按剩余额度封顶 / 全选本页增量补齐 / 已全选再点=取消本页 / 部分选中=半选态） | `.../alertTargetPicker.spec.ts`（10 例） |
| job 逐家庭事务 / 幂等 / 空库 / 截断 / 四处登记 | `backend/tests/services/test_watchlist_alert_job.py`（7 例） |
| overview 端点只读（不产生通知、规则不被停用）、家庭隔离、无行情品类 | `backend/tests/domains/test_watchlist_alerts.py` 末尾 3 例 |
| 展示名走反查链（快照优先 / 名录回退 / 指数不回退 funds / 场内裸码 / 经理 / 抽屉同口径 / 通知标题） | 同文件「展示名」段 7 例 |
| 配额（免费 10 条被拦 / 付费不限 / 改阈值不耗额度 / 停用仍计条数 / overview 下发 quota） | 同文件「配额」段 6 例 |

### 12.4 明确不做

- **不做站外推送**（#508 保持未做）；
- **不做实时行情异动监控 / 智能预警**：本仓只有日频收盘数据；
- **不预置「涨到 +15% 就卖」这类产品建议**：阈值一律由用户自定，文案只说「你设的线」。

### 12.5 三轮：按 ui-ux 系统性意见改 UI/UX（源 CNB #1684 三轮）

> ui-ux-pro-max 出了 7 条系统性意见（源 CNB #1684 评论，逐条标注
> 保留 / 增量 / 冲突需改）。其中 **2 条真冲突**是「owner 截图直接指出、二轮 diff 确实没碰到」
> 的，其余 5 条是打磨；本次一轮做完，改动**全在前端展示层**，没碰后端配额 / 展示名判据。

| # | 意见 | 二轮现状 | 本版处置 |
|---|---|---|---|
| 1 | 名称：徽标 + 兜底，编码不渲两遍 | 反查链已修 | `identityOf` / `marketBadgeOf`（纯函数）：`name ∉ {symbol, 裸码}` 时兜底「代码待补名称」，**编码只在 `code` 一处出现**；徽标取 `venue` / `asset_type` / 代码段（沪A / 深A / 科创 / 创业板 / 北交 / 场外 / 场内 / 指数），认不出就不编一个 |
| 2 | 列表行信息架构 | 每行都写完整教学句 | 未设提醒的行只写「未设提醒」；教学句只在**空态**出现一次（ui-ux「Empty States」：给帮助 + 动作，不是每行都念一遍） |
| 3 | 添加预警：多选 + 全选 + 批量 | **单选** +「去设置」 | **冲突·已改**：`useAlertTargetPicker`（多选 / 全选本页 / 按剩余额度封顶）+ `AlertTargetRow` + 底部「去设置（N）」；全市场页签保留 `useAssetSearch`；阈值仍走 `AlertRuleEditor`（不复制第二份） |
| 4 | 额度：进度条 + 满额可解释 | 一行小字 | `quotaView` 三档（`ok` / `near` / `full`）+ `AlertQuotaBar`（进度条随用量变色、near 给「再设 N 条将达上限」、full 常驻「已达免费上限，开通后不限」） |
| 5 | 消息中心页头三颗裸文字按钮 | **仍是 `.notice-page__action`（无边框无底色）** | **冲突·已改**：三颗改 `el-button` 描边次级按钮 + SVG 图标（`ep:finished` / `ep:bell` / `ep:setting`，装饰图标 `aria-hidden`，文字承担可访问名），窄屏 `flex-wrap` 不横滚 |
| 6 | 按钮 40 / 32px 按上下文 | 全页去掉 small | 口径澄清：**表单按钮 40px**（`size="large"`）用于「保存默认设置 / 添加预警 / 弹窗去设置 / 保存提醒」；**工具条 32px**用于自选页「提醒中心 / 管理」（两者现在同型同高） |
| 7 | 距现价提示 | 三类口径已对 | **保留不动**（`priceDistance` / `pctDistance` / `drawdownDistance`） |

两条设计底线照旧：胶囊只给 Toggle / Badge / 分段控制器 / 搜索框 / 数字徽章（**所有按钮 `--radius-sm` 6px**）；
图标一律 SVG、不用 emoji。

**机械化判据**（`alertCenterWiring.spec.ts` 新增 5 条 + `alertCenterModel.spec.ts` 新增 16 条 +
`alertTargetPicker.spec.ts` 10 条）：满额入口**不静默置灰**（不绑 `:disabled`，改走 `openAddDialog` 弹原因）；
消息中心页头样式块里**没有** `background:none` / `border:none`；添加预警**不再有单选** `selected = ref`；
未设提醒行**没有**教学长句；名称兜底与徽标各有纯函数用例。

**顺带修掉的**：`ensureWatchlistItem` 逐只建+逐只 `load()` ⇒ 改 `ensureWatchlistItems` 批量建、**统一拉一次**
（选 10 只要拉 10 次全量 overview 是原形态）。

**已知边界（本版仍未做）**：真机走查（本地无后端与登录态）；「开通」在仓内**没有落地页**
（`ProPaywall` 的 CTA 也是 `disabled` +「升级通道随付费体系建设后开放」），故满额提示写文案
不给跳转链接——等付费体系有入口再补。

### 12.6 复核轮（ui-ux 判「7 条零偏差、可收口」后的两条可选建议）

| 建议 | 处置 | 判据 |
|---|---|---|
| 弹窗底部「去设置」的 `\|\| quotaFull` 走不到（满额在 `openAddDialog` 已 return） | **删掉**，不留两处口径 | 满额 ⇒ 剩余额度 0 ⇒ `selectableLimit` 已把可勾数封到 0 ⇒ `!picked.length` 本来就挡住；`alertCenterWiring` 断言弹窗里既无 `quotaFull` 也无 `quotaBlocksAdd`，入口那颗仍走 `quotaBlocksAdd(quota.value)` |
| 额度封顶时「全选本页」仍显示未选中 | **加半选态**（`partiallyPickedOf` + `el-checkbox :indeterminate`） | `alertTargetPicker` 2 例：封顶只勾上一部分是半选；一只没勾 / 全勾满都不算半选 |

半选态用 `el-checkbox` 而不是原生 `<input type="checkbox">`——原生控件画不出 indeterminate，
而「本页 10 只、只剩 2 条额度，全选后只勾上 2 只」正是它要表达的形态。

### 12.7 运行态走查（2026-12-19，真浏览器 + CDP 无障碍树）

复核时留了两条「没跑成」的走查点。本轮把它们**真的跑了**：把 `AddAlertDialog` 挂在
最小 Vite 页上（真实 `el-dialog` / `el-checkbox` / 令牌样式，配额设 8/10、本页 3 只），
用 Playwright 点，再用 CDP `Accessibility.getFullAXTree` 读无障碍树。

| 走查点 | 结论 |
|---|---|
| 375px 窄屏不横滚 | ✅ `documentElement.scrollWidth == innerWidth == 375`，对话框 343px 居中、无子元素越界（`.el-dialog__body` 的 `scrollWidth 319 > clientWidth 311` 是 `SegmentedControl` 的内边距溢出 8px，`overflowX: visible` 且无元素越界，**不是横滚**） |
| 额度封顶全选 → 半选 + 提示 | ✅ 点「全选本页」后本页只勾上 2 只、全选框画半选（`el-checkbox__input.is-indeterminate`）、弹「剩余额度只够再选 2 只…」、底部「去设置（2）」 |

**走查推翻的一条复核判断**（ui-ux 的小提醒）：`el-checkbox` 的半选**会**向读屏暴露。
实测 element-plus 2.14.9 把 `aria-checked="mixed"` 打在 **label** 上（`checkbox.vue` 渲染函数），
而 label 上的 `aria-checked` 不构成无障碍树的状态（单独测过：只有 label 有 aria-checked 时
AX 仍是 `checked=false`）——**但** EP 同时把 `indeterminate` 写在原生 input 上，而原生
`indeterminate` 本身就让 Chromium 报 `checked="mixed"`。故**不加 aria-label 也已经对**
（实测初次点击后 AX = `mixed`）。仍加了 `:aria-label`，但只报 indeterminate 说不了的
那一项：`全选本页：已选 2 / 3`（名字里**不写**「部分选中」，那由 `mixed` 承载，不重复念）。

**走查抓到的一个真缺陷**（静态走查看不见、单测也看不见）：半选态下再点一次「全选本页」，
三处口径会分叉。`model-value` 前后都是 `false`（`allPickedOnPage` 没变）⇒ Vue 的
`vModelCheckbox` 见 `value === oldValue` 直接 return、**不回写 DOM**；而浏览器点击本身会
清掉 `indeterminate` 并翻转 `checked` ⇒ 视觉仍是半选（class 来自 props），DOM 却在
`true/false` 之间交替，AX 念出来的 `checked` 在 `mixed → false → true → false` 之间漂。
⇒ `syncSelectAllDom()`（`nextTick` 里按 props 复算 `input.indeterminate` / `input.checked`）。
修后连点三次稳定 `mixed`，与视觉一致。判据：`alertCenterWiring`「半选态点击后把 DOM 对齐回 props」。
（键盘 Space 路径同样验过：`Space` 后已选数正确、读屏一致。）

**顺带修的一句提示**：额度用光时再点全选（`room === 0`），旧文案是「剩余额度只够再选 **0** 只，
已选前 0 只」——念起来像绕口令、读起来像「点了没反应」。改为复用 `toggle()` 那句
「本次最多可选 N 只（受剩余提醒额度限制）」。判据：`alertTargetPicker`「额度已用光（room=0）」。

### 12.8 四轮：徽标口径收口 + 按评判标准补齐混排表（源 CNB #1684 四轮）

owner 2026-12-19：**「徽标做到 1 范围的话按照你说的评判标准，看一下哪里是混排的，需要分辨都
加上。别忘了探视页面。顺便把备注加上，下次维护者用的时候自己评估一下。」**

**一、评判标准写在三处（下次维护者自己判断，不用问人）**

| 载体 | 写什么 |
|---|---|
| `frontend/src/utils/marketBadge.ts` 文件头 | 两条判据（跨市场混排 / 已有字段分不出）+ 只做交易所级的理由 + 判定顺序 |
| `components/ProductDisplay/index.vue` 顶部注释 | 同上（加/不加由父组件决定），并点名「单一品类表**不要加**」 |
| `docs/design/components.md`「市场徽标（badge）」小节 | 判据 + 已加表清单（12 处）+ 刻意不加清单（6 处）+ 改动时自查 |

**二、只做交易所级（owner 拍板的 ① 档），板块级不做**

`沪 / 深 / 北 / 港 / 美` + `场外` + `指数`。**不做** 科创 / 创业板 / 北交（要按代码段推，
会重新打开 `core/venues.py` 那条「不许靠代码形态猜市场」的口子）；**「场内」不出徽标**
（有前缀的已显示沪/深/北，无前缀的场内标的是猜）。判不出 → 空串 → 不渲染。

**三、收口掉「第二份实现」**

`alertCenterModel.marketBadgeOf` 此前是**第二份**实现，且已漂移出两处不一致（按代码段推
板块级 + 给 `bond` 硬写「可转债」）。现在它转调 `@/utils/marketBadge` 的唯一实现，两份不再漂
（`marketBadgeWiring.spec.ts` 用「全仓只此一处 `export function marketBadgeOf`」把它钉死）。

**四、补齐混排表（含探市）**

自选 product 列 / 首页自选摘要 / 交易流水资产列 / 账户明细持仓 / 全面盘点持仓 / 清仓周期
（表 + 卡 + 月）/ 资产全景分组明细 / 组合持仓 / 未归档持仓 / 逐持仓股息率 / MCP 导入流水预览
/ **探市观察列表（桌面表 + 移动卡）**；提醒中心走 `identityOf.badge`（同一实现）。

**刻意不加**（单品类 / 单市场）：基金体检 `CheckupTable`、E 账户对账 `ReconcileTable`、
经理任职基金 `ManagerFundList`、投顾成分基金 `AdvisorHoldingsTable`、非投资资产表
`CategoryAssetTable` / `OtherInvestmentTable`。

**五、后端只差一行**

`core/constants.MARKET_LABELS` 补 `'BJ': '北交所'`（`watchlist.market` 存的就是
SH/SZ/BJ 命名空间，缺 BJ ⇒ `marketLabel('BJ')` 回显原键，与 #1969 P0 同形）；
前端镜像 `constants/market.ts` 同步。**零迁移、零新表、零新端点**。

**判据**：`frontend/src/utils/__tests__/marketBadge.spec.ts`（9 例判据）、
`marketBadgeWiring.spec.ts`（23 例接线：15 处已加 + 6 处刻意不加 + 唯一实现）、
`components/ProductDisplay/__tests__/productDisplayBadge.spec.ts`（5 例组件契约：
badge 默认空串 / 元信息行渲染 / 组件不自算）、
`backend/tests/core/test_asset_types_enum.py::test_enums_endpoint_includes_bj_market_label`。
前端全量 `vitest run` **310 文件 3804 passed**，`vue-tsc` / `eslint` / `stylelint` / `prettier` 全绿。

### 12.9 五轮：提醒中心功能增强（2026-12-19，用户「只改功能、不动 UI 风格」）

用户要求先把提醒中心的**功能**补齐（UI 风格不参考外部实现）：

| 能力 | 落地口径 |
|---|---|
| 预设模板 | 股票类（跌幅 5 / 涨幅 5 / 回撤 20）、混合类（3 / 3 / 12）、债券类（1 / 1 / 5）；弹窗多选标的（默认按后端 `preset_category` 预选同类，可增减），一键逐只逐类 upsert；套用后仍可在单标的编辑器改个别值。弹窗按「新增条数 vs 剩余额度」预先提示，避免中途 429。 |
| 触发记录 | `GET /api/watchlist/alerts/history/`（只读，取本家庭 `notifications` 表 `source_type='watchlist_alert'`，倒序，limit 1~100 默认 20）；页面「最近触发记录」卡展示标题 / 正文 / 触发时间。 |
| 规则生命周期 | 停用 / 已触发规则在标的行单独列出（`inactiveRuleSummary`：已触发 · 时间 / 已停用），不再从「已设提醒」筛选里消失；幅度类删除按钮文案为「恢复默认」（删掉单标的覆盖行即沿用家庭默认），到价 / 持有收益率类为「删除」；`DELETE /api/watchlist/alerts/<id>/`。 |
| 单日涨幅 | 新类型 `CHANGE_UP`（与 `CHANGE_PCT` 对称，只报上涨方向）；纳入家庭默认（`MAGNITUDE_TYPES` / `DEFAULT_SETTINGS` / `THRESHOLD_BOUNDS`）。 |
| 持有收益率提醒 | 新类型 `HOLDING_RETURN_UP` / `HOLDING_RETURN_DOWN`（逐标的，不走家庭默认）；按 `active_holdings` 的加权成本算持有收益率，无持仓跳过；越线首次提醒后按 `step_pct` 步进再次提醒，未越线时重置 `last_triggered_value`；状态存 `watchlist_alerts.step_pct` / `last_triggered_value`。 |

**后端口径**：`alerts/rules.py` 新增判据与文案纯函数；`alerts/service.py` 的 `refresh_alerts`
按需加载持仓成本（`load_holding_costs`），触发态落库抽到 `_apply_trigger_state`；
`alerts/overview.py` 下发 `item.preset_category` 与 `holding{has_holding, quantity, cost_price, return_pct}`；
`migrations_watchlist.py` 走 `_add_columns_if_missing` 双引擎通道补列（PG/SQLite 均覆盖）。

**前端口径**：`alertCenterModel.ts` 保留全部纯函数（`riseDistance` / `holdingReturnDistance` /
`ruleStatusOf` / `inactiveRuleSummary` / 预设模板与配额估算）；编辑器状态抽到
`composables/useAlertRuleEditor.ts`（满足 `.vue` 400 行门禁）；新增 `PresetApplyDialog.vue`
与 `AlertHistoryCard.vue`，`AlertItemCard.vue` 承接停用态与删除 / 恢复默认事件。

**本轮明确不做（P2/P3，登记在 `docs/spec/tech-debt-register.toml`，后续再评估）**：
1. 估算日涨跌提醒（盘中用估值口径提前提醒，而非等官方净值）；
2. 自定义提醒时间（当前扫描跟随日跑 job / 懒触发，不提供用户级时间窗口）；
3. 基金规模变化提醒（依赖基金规模数据的定期对比）。

**判据**：后端 `tests/services/test_watchlist_alert_rules.py`、
`tests/domains/test_watchlist_alerts.py`、`tests/services/test_watchlist_alert_job.py`；
前端 `alertCenterModel.spec.ts`（纯函数：涨幅 / 持有收益率 / 状态机 / 预设模板与配额）、
`alertCenterWiring.spec.ts`（接线：模板弹窗 / 触发记录 / 生命周期 / 新类型）。

## 13. 统一消息中心 shell（2026-12-19）

> 用户 2026-12-19 拍板：把分散的「消息 / 提醒中心 / 消息设置」收进同一个消息中心 shell，
> 用三个顶级页签切换；原路由保留为直接可达地址；铃铛浮层底部不再堆快捷入口。

### 13.1 信息架构

| 页签 | 路由（保留不变） | 原名称 | 内容 |
|---|---|---|---|
| 消息 | `/notifications` | 消息中心 | 当前策略信号 + 待办 / 提醒 / 归档列表 |
| 提醒规则 | `/asset/alert-center` | 提醒中心 | 家庭默认 / 我的标的 / 配额 / 添加预警 |
| 通知设置 | `/settings/notifications` | 消息设置 | 弹窗总开关 / 静音类别 / 查看频率 |

- 三页共用 `components/NotificationHubShell`：`PageHeaderBar`（标题统一「消息中心」，
  副标题按当前页说明）+ `SegmentedControl` 页签（`aria-label="消息中心分区"`）。
  切页签只改路由，不改 URL 形态；三页仍可被外部直接打开 / 书签访问。
- 页头操作槽保留各页自己的主操作（消息页「全部已读 N」、提醒规则页「添加预警」），
  但不再放「提醒中心 / 消息设置」两颗跳转按钮——跳转已由页签承担。
- 页签不新增侧边栏菜单（`showLink: false` / `hidden` 照旧，`routeRankGuard` 不变）。

### 13.2 铃铛浮层底部只留两件事

- 左：`全部已读 N`（仅当有可清的提醒 N > 0 时出现）；
- 右：`查看全部 ›`；
- 删掉底部「提醒中心」「消息设置」两颗快捷入口 —— 它们已收进消息中心页签，
  浮层只负责「快速处理 / 查看全部」，不再当第二份导航。

### 13.3 提醒规则未读触发数（只读）

- `GET /api/notifications/unread-count/` 在原有 `unread_count` 之外新增
  `watchlist_alert_unread_count`（`GET /api/notifications/` 同名字段同步下发）。
- 口径与消息中心未读同源：复用 `notification_presenter.unread_items` 的折叠 + 过期过滤，
  只数 `source_type='watchlist_alert'` 的未读组数；不另写扫描 / 计数、不写库。
- 前端 `NotificationHubShell` 把它作为「提醒规则」页签的数量徽章（仅 >0 显示）。
- 不新增端点（`docs/spec/api.md` 端点表不变）。

### 13.4 判据

- 页签组件接线：`frontend/src/views/notifications/__tests__/notificationHubWiring.spec.ts`
  （三页都用统一 shell / 路由保留 / 铃铛底部只剩两项 / 徽章取只读字段 / 0 不显示）；
- 后端：`backend/tests/services/test_notification_source_counts.py` +
  `backend/tests/domains/test_notifications_api.py`（只数自选提醒、折叠 / 过期 / 已读 / 家庭隔离、
  两处端点都带字段）；
- 原 `alertCenterWiring.spec.ts` / `notificationPushWiring.spec.ts` 的入口断言随 IA 更新。

## 14. 单路由页签 + 统一内容列（2026-12-22，源 CNB #1877）

> 用户 2026-12-22 原话：「现在三个不同的路由……点一下要跳转的话，给用户的体验好像
> 并不是很好，每一次去点击之后，页面相当于整个会刷新」「有的太宽，有的太窄，
> 就不太统一」。

### 14.1 为什么「切页签像整页刷新」（根因，不是观感）

布局层 `layout/components/lay-content/index.vue` 用 **`route.fullPath`** 作
`<component :key>`。三条独立路由 ⇒ 切页签就是换路由 ⇒ 组件销毁重建 ⇒
三页各自的 `load()` / `loadHistory()` / `getUnreadCount()` 全部重跑一遍。
壳没变，但页面会闪一下、滚动位置丢失。

⇒ **单路由 `/notifications`** + 组件内页签（`views/notifications/hub.vue`）：
面板首次进入才挂载，之后用 `v-show` 切换。

### 14.2 三条硬边界（每条都踩过）

1. **页签切换不写回 URL**：`router.replace({ query })` 同样会改 `fullPath`
   ⇒ 组件重建，等于把坑搬了个位置（同 `views/asset/inventory/index.vue` 的结论）。
   `?tab=` **只作入站寻址**（旧路由 redirect / 分享链接），页内切换只改组件状态。
2. **旧地址保留为 redirect，不是删掉**：`/asset/alert-center` 与
   `/settings/notifications` 是外部书签与站内入口（自选页「提醒中心」按钮、
   速览抽屉）的落点，删掉就是 404。redirect 函数把原 query 原样带走（
   `{ ...to.query, tab }`）——丢 query 会静默退回别的面板。
3. **面板不再自带 shell**：三块面板各挂一次 `NotificationHubShell` 会在同一页
   渲出三个页头。面板只渲染内容；主操作（「全部已读 N」/「添加预警」）用
   `<Teleport :to="'#' + HUB_ACTION_SLOT_ID" defer>` 挂进壳的页头操作槽，
   并用 `useHubPanelActive(...)` 自判激活态（Teleport 内容不继承外层 `v-show`）。

### 14.3 内容列统一

三页此前各写一档：消息 `720px` / 通知设置 `900px` / 提醒规则 `--layout-content-width`
（1400）。切页签时 `PageHeaderBar` 的左右边缘跟着跳。
现在**由壳上写一次** `max-width: var(--layout-content-width)` + `padding: 0 var(--space-standard)`
（`views/notifications/hub.vue` 的 `.notify-hub__body`），面板不再自写宽度。
规范依据：`frontend/design.md`「容器宽度单一来源」（`--layout-content-width`）。

### 14.4 切面板的未保存守卫（单路由带来的新缺口）

切页签不再是路由导航 ⇒ 面板里的 `onBeforeRouteLeave`（#1880 的「默认设置改了没保存
要问一句」）在切页签这条路上**整条失效**。
⇒ 壳提供 `provideHubPanelGuard`（`components/NotificationHubShell/hubLeaveGuard.ts`），
提醒规则面板登记 `confirmDiscard`；用户点「留在这里」时**不切换**（不是切了再问）。

### 14.5 判据

- `frontend/src/views/notifications/__tests__/notificationHubWiring.spec.ts`
  （单路由挂 hub / 三面板都不自带 shell / `v-show` + 首次挂载门 / **不写回 URL** /
  redirect 原样带 query / Teleport 进操作槽 / 内容列一档）；
- `frontend/src/views/asset/alert-center/__tests__/alertCenterWiring.spec.ts`
  （旧地址 redirect / 面板由 hub 挂载 / 「添加预警」走 Teleport）；
- 路由守卫：`node scripts/check_router_links.mjs`（三条旧地址都在路由表里，非死链）；
- `pnpm -C frontend exec vitest run src/views/notifications src/views/asset/alert-center src/router/__tests__`。

## 15. 套用模板：批量端点 + 宽版双栏 + 不让用户干等（2026-12-22，源 CNB #1877）

> 用户原话：「套用模板……一直在后面去记录数据，写数据的时候为什么这么慢呢？
> 用户点了之后必须在这个页面上一直等着吗？」「现在出来的这块，信息密度有点太高了」。

### 15.1 慢的根因不是写库，是**串行往返**

`applyPreset` 是 `for 标的 × for 规则 await upsertAlert`：选 50 只 × 3 条 = **150 次
串行请求**，最后再 `await load()` 全量重拉。弹窗只能一直转圈。

⇒ 新增 `POST /api/alerts/preset-apply/`（一次请求 + 一个事务 + 配额一次性校验）：

| 边界 | 处置 |
|---|---|
| 已有同类规则（含停用 / 已触发） | **跳过**（`skipped`，只补空缺不覆盖） |
| 无行情品类（经理 / 投顾组合 / 指数） | 跳过并记 `skipped_unsupported`，**不整批失败** |
| 配额超限 | `ensure_can_add(adding=N)` 一次性校验 ⇒ **整批回滚**（429 / 3006） |
| 上限 | 200 只 / 20 条规则（超过就该分批；一次事务塞几千行是另一种慢） |

前端：**乐观** —— 成功后先就地补空缺（列表立刻变成功态），再后台重拉 overview 校正
（重拉失败不改已成功的写入：那只是数字「旧一点」）。

### 15.2 弹窗改宽版双栏

`--dialog-width-compact`（440px）里塞三套模板卡 + 阈值 + 工具行 + 可滚标的列表 ⇒
用户说「信息密度太高」。现在切 `--dialog-width-wide`（720px）**两栏**：
左栏「选模板 + 这套模板写什么阈值」（决定），右栏「套在哪些标的上」（挑对象）；
窄屏（< 768px）回退单栏。

### 15.3 判据

- 后端 `backend/tests/domains/test_asset_alerts.py`：
  `test_preset_apply_batch_creates_rules_in_one_request` /
  `..._skips_existing_rules_without_overwriting`（自设阈值不被改）/
  `..._quota_exceeded_rolls_back_whole_batch`（429 + 一行都不写）/
  `..._skips_unsupported_asset_type_without_failing`；
- 前端 `alertCenterWiring.spec.ts`「套用模板走批量端点」（一次请求 / 无串行循环 /
  乐观更新 / 宽版双栏）；
- `python scripts/check_api_conventions.py`（新端点尾斜杠 + api.md 逐条一致）。

## 16. 提醒与自选解耦：池外标的直接设提醒（2026-12-22，源 CNB #1877）

> 用户原话：「现在添加预警……去全市场里面去添加预警的时候，它又提示你不在自选里面。
> 实际上我们现在的代码里面已经把这个限制放开了，就是说没有加入到自选里面的话，
> 也可以设置……这个提醒和自选是两回事。」

写路径（`POST /api/alerts/` 按业务键建规则）与读 / 扫描路径
（`collect_targets` 并上「仅规则」业务键，源 CNB #1879）都已解耦，**前端那两句阻断式
文案是最后一处遗留**：

| 位置 | 之前 | 现在 |
|---|---|---|
| `index.vue` `onAddTargets` | 「所选标的还不在自选 / 持仓里，请先加入后再从本页设提醒」 | 池外标的照样进抽屉；无行情品类（经理 / 投顾组合 / 指数）跳过并说一句 |
| `AddAlertDialog.vue` 全市场页签 | 行副信息「加入自选并设置」+ 提示「需先加入后再从本页设阈值」 | 「可直接设提醒」；无行情品类从结果里滤掉 |
| 池外行数据 | 没有行 ⇒ 没有抽屉可开 | `syntheticRow` 造一条合成行（`source='alert'`、`quote` 全 null 不拿 0 兜底） |

口径：**提醒与自选是两件事**。自选是「我要盯的标的」的收藏，提醒是「这个价格/幅度越线
告诉我」的规则；规则挂业务键，保存后 `load()` 用后端真实行替换合成行。

判据：`frontend/src/views/asset/alert-center/__tests__/alertCenterWiring.spec.ts`
（页面无阻断文案 / 全市场页签无「加入自选并设置」/ `supportsAlert` 与后端同口径）；
后端 `backend/tests/domains/test_asset_alerts.py::test_rule_only_target_is_listed_and_scanned`。
