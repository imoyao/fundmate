# 策略诊断进消息流：通知中心 / 首页 / 产品详情

> 2026-12-18 · 设计定稿，待实现
> 关联：`docs/design/notifications-ia.md`（消息四层 IA）、`docs/design/strategy-signal-alert-design.md`（跃迁预警）、
> `frontend/design.md`（令牌与组件）、`docs/design/components.md`（强制复用清单）

---

## 0. 结论先行

| 落点 | 改成什么 | 一句话理由 |
|---|---|---|
| `/notifications` | 页头下方新增「当前策略信号」区块（独立于分段） | 消息是**事后**通知，用户看不到「现在」是什么状态 |
| 首页「近期动态」 | 静态派生快照 → 实时策略信号，显式三态 | 现文案「数据加载中…」把「失败」和「空」都说成加载中 |
| 产品详情 | 新增 `ProductSignalSection`（`id="nav-signal"`）+ `?section=signal` 深链 | 信号要能落到「这只标的为什么是这个状态」 |
| `/notifications` UI | 对齐 `notifications-ia.md` §7.3 / §8，删掉无后端支撑的控件 | 现实现有 3 处与规范不一致，且「标为未读」没有端点 |
| 策略配置页 | 精简说明与重复区块，保留作用域切换与深链 | 页面承载了两件事，用户找不到重点 |

**统一约束**：三处共用 `GET /api/strategy/engine/diagnosis/` 这一个端点，但**入参口径分两种**：

| 落点 | 调用 | 后端分支 | 响应形状 |
|---|---|---|---|
| `/notifications`、首页 | `getEngineDiagnosis()`（不传参） | `diagnose_holdings`（家庭全量） | `{family_id, holding_count, items[]}` |
| 产品详情 | `getEngineDiagnosisForSymbol(symbol)` | `diagnose_symbol`（单标的） | **单个 `DiagnosisItem`**（不是 `{items}`） |

`strategy=` 与 `symbol=` 是**两个不同的过滤器**：前者是策略 code 列表，后者是标的代码。
把 symbol 传进 `codes`（即 `getEngineDiagnosis([symbol])`）会被后端当成未知策略静默忽略，
结果是「跑全量策略、看全部持仓」——既贵又答错问题（`backend/app/domains/strategy/engine/views.py:51-58`）。
单标的必须走 `symbol=`。
**不写库、不加端点、不新增通知表**；`message_specs.STRATEGY_SIGNAL.action_path` 保持
`/asset/strategies?symbol=&strategy=` 不变（跃迁消息仍落策略配置页，那是「处理入口」；
本设计新增的是「当前状态」的只读视图）。

---

## 1. 问题（file:line）

1. **消息中心只讲过去**。列表来自 `notifications` 表（`useNotificationCenter.ts:66`），而
   `strategy_signal` job 只在**状态跃迁**时 emit（`docs/design/strategy-signal-alert-design.md`）。
   用户看到「昨天跌破长期线」，却查不到「今天还在不在长期线下」。
2. **首页「近期动态」名不副实**。`homeFeed` 是 `useWelcomeData.ts:275-317` 用当日汇总
   computed 出来的快照（收益 / XIRR / 温度 / 记账天数），不是事件流；渲染层
   `WelcomeFinanceFeed.vue:39-45` 的 `v-else` 恒写「数据加载中…」——**请求失败也显示这句**，
   失败与空态不可区分（AGENTS.md「空 ≠ 没拿到」同族）。
3. **产品详情没有策略落点**。`useProductPageNav.ts:16-44` 的 `NAV_LABELS` 无 `nav-signal`；
   `usePageNav.ts:218-240` 的 `goTo` 只服务点击，**没有 `?section=` 深链消费方**。
4. **`/notifications` 与规范有 3 处偏差**：焦点行用 `--brand-100`（`index.vue:186`，规范是
   `--bg-soft` + 2px `--brand-700` 竖条）、折叠后缀写 `+{{ n }}`（`index.vue:55-57`，规范是
   `已折叠 {n} 次`）、批量按钮写「全部标为已读」（`index.vue:18`，规范是 `全部已读 {n}`），
   且成功后无回执。
5. **策略配置页把两件事装在一页**：目标配比（配置）+ 策略诊断（读状态）。说明段落与
   诊断卡头部重复，用户要滚过两屏解释才看到信号。

---

## 2. 数据契约（不改后端）

```ts
// frontend/src/api/strategyEngine.ts
getEngineDiagnosis(codes?: string[]): Promise<{ data: DiagnosisData }>          // 家庭全量
getEngineDiagnosisForSymbol(symbol: string): Promise<{ data: DiagnosisItem }>   // 单标的

interface DiagnosisData {
  family_id: number;
  holding_count: number;
  items: DiagnosisItem[];
}

interface DiagnosisItem {
  symbol: string;
  name: string;
  asset_type: string;
  sample_size: number;
  as_of: string;
  data_sufficient: boolean;
  signals: EngineSignal[];
}
interface EngineSignal {
  strategy_code: string;
  action: "buy" | "hold" | "reduce" | "sell" | "watch";
  reason: string;
  metrics: Record<string, unknown>;
  as_of: string;
  state_since?: string;
}
```

- **合规红线**：只陈述「规则落在哪个区间」。`ACTION_LABELS` 是与后端消息正文同一套的**契约词**
  （`diagnosisModel.ts:22-28`），不得改；页面显示一律走 `ACTION_DISPLAY`（`diagnosisModel.ts:36-42`）。
  全链路不得出现「建议买入 / 建议卖出」。
- **不缓存**：进页面拉一次；不做 sessionStorage / 全局 store（信号是时点事实，缓存会让
  「刚刚还在」与「现在没了」说不清）。
- **超时**：单次调用 30s。区块独立加载，不阻塞页面其它请求，也不 `await` 在首屏关键路径上。

---

## 3. 条目模型（纯函数，可单测）

新增 `frontend/src/views/asset/strategy-config/components/strategySignalFeed.ts`（与 `diagnosisModel` 同目录，避免 utils 反向依赖视图层模型）：

```ts
export interface SignalFeedItem {
  key: string;          // `${symbol}:${strategy_code}`
  symbol: string;
  name: string;         // 空名回退 symbol
  assetType: string;
  strategyCode: string;
  strategyName: string;
  action: SignalAction;
  actionLabel: string;  // 契约词（aria / title）
  actionDisplay: string;// 页面显示词
  reason: string;
  timeText: string;     // as_of 的 MM-DD
  path: string;         // 见 §3.2
}

export function toSignalFeedItems(
  items: DiagnosisItem[],
  limit: number
): { items: SignalFeedItem[]; total: number };
```

### 3.1 收录与排序

- **收录**：`data_sufficient === true` 且 `action !== "watch"` 的信号。`watch` 是「暂不判定」，
  放进「当前信号」只会稀释注意力。
- **排序**：`sell` → `reduce` → `hold` → `buy`；同档按 `as_of` 倒序，再按 `name` 升序
  （稳定可复现，便于测试）。
- **去重**：同一 `symbol + strategy_code` 只留一条（后端理论上不会重复，前端不假设）。
- **截断**：`limit` 由调用方给（消息中心 5、首页 3、详情页不限）；`total` 为截断前条数，
  用于「另有 n 条」。

### 3.2 跳转路径（唯一出口）

```ts
const base = productRoute({ assetType, symbol });   // 白名单品类，如 /fund/004369
path = base
  ? `${base}?section=signal&strategy=${encodeURIComponent(strategyCode)}`
  : `/asset/strategies?symbol=${encodeURIComponent(symbol)}&strategy=${encodeURIComponent(strategyCode)}`;
```

- `productRoute` 是**唯一映射表**（`productIdentity.ts:100-105`），禁止页面自己拼 `/${assetType}/${symbol}`。
- `bond`（可转债）**不在** `DETAIL_ASSET_TYPES`（`productIdentity.ts:61-68`），`productRoute` 返回空串
  ⇒ 自动回退策略配置页深链。这是**预期的降级**，不是 bug：可转债详情一期只做外链。
- `strategy` 参数供详情页区块内高亮对应策略行（1.2s），也供策略配置页现有深链复用。

### 3.3 文案

全部新增中文进 `diagnosisModel.ts` 的 `SIGNAL_FEED_TEXTS`（PRD 4.3「文案唯一出口」），组件零裸字符串：

| 键 | 文案 |
|---|---|
| `sectionTitle` | `当前策略信号` |
| `sectionAction` | `全部信号` |
| `more(n)` | `另有 {n} 条` |
| `loading` | `正在检查策略信号…` |
| `error` | `暂时取不到策略信号` |
| `retry` | `重试` |
| `empty` | `当前没有触发中的信号` |
| `emptyNoHoldings` | `还没有可诊断的持仓` |
| `homeEmpty` | `暂无触发中的信号` |
| `detailEmpty` | `这只标的当前没有触发中的信号` |
| `detailError` | `策略信号暂时取不到` |
| `since(t)` | `自 {t}` |

---

## 4. 三处落地

### 4.1 `/notifications` 顶部区块

**位置**：页头（`消息` + 批量按钮）之后、`SegmentedControl` 之前。它是「当前状态」，
分段是「消息」，两者不并列。

**结构**：`CardBlock` + `SectionHeader title="当前策略信号"` + `#action` 插槽的
`全部信号 ›`（→ `/asset/strategies`）。行：左侧名称 + `ACTION_DISPLAY`，右侧 `timeText`；
整行可点，`title` 用 `actionLabel`（契约词，可访问性）。

**三态**（`useStrategySignalFeed` 统一暴露 `loading / error / items / emptyKind`）：

| 态 | 判据 | 表现 |
|---|---|---|
| 加载 | 请求未回 | 一行 `正在检查策略信号…`（`role="status"`），**不占骨架高度** |
| 失败 | 请求抛错 | `暂时取不到策略信号` + `重试`（`role="alert"`），**不得显示空态文案** |
| 空 · 无持仓 | 响应 `items.length === 0` | `还没有可诊断的持仓` |
| 空 · 无信号 | 有 items 但全部 `watch` / `data_sufficient=false` | `当前没有触发中的信号` |

**边界**：区块不参与分段计数、不受 `counts` 影响；`?focus=` 定位仍只作用于消息行。

### 4.2 首页「近期动态」

- 数据源换成同一个 `useStrategySignalFeed(3)`；`useWelcomeData` 的 `homeFeed` computed
  **整体移除**（`HomeFeedItem` 类型一并删，避免留死代码）。
- `WelcomeFinanceFeed.vue` 行数只减不增：把卡片内容抽成
  `views/welcome/components/WelcomeSignalFeed.vue`（新组件，持有三态与点击），
  原 L13-46 替换为一行 `<WelcomeSignalFeed :state="signalFeed" @retry="…" />`。
- 标题从「近期动态」改为「策略信号」——它现在真的是信号；「近期动态」这个名字留给将来的事件流。
- 失败态必须与空态分开（当前实现的最大问题）：失败显示 `信号暂时取不到` + 重试。
- **不拉满右栏**：新组件在左栏 `lg:col-span-8`，右栏心理账户的高度契约
  （`welcome-mental-account-layout.spec.ts`）不受影响；`CardBlock` 不加 `h-full`。

### 4.3 产品详情 `ProductSignalSection`

- 新文件 `views/product/components/ProductSignalSection.vue`，**根元素就是**
  `<section id="nav-signal">`（`ProductDetailSections.vue` 是多根组件，锚点必须直接挂区块根，
  否则 `[id^="nav-"]` 扫描不到）。
- 位置：`ProductDetailSections.vue` 中紧随 `ProductProSection`（L119）之后、`ProductHoldingsSections` 之前。
- **品类门控**（自门控，与 `ProductProSection` 同模式）：只对 `fund` / `stock` / `etf` 渲染；
  `manager` / `index` / `portfolio` 没有持仓净值序列，整块不渲染（不制造「暂无信号」空壳，
  也不进页内导航）。同一品类内只要 resolve 成功**始终渲染**（无数据走空态），
  不按数据有无条件消失——否则 `NAV_LABELS` 的导航项时有时无，打坏
  `product-detail-page-nav.spec.ts` 的稳定性。
- 内容：`SectionHeader title="策略信号"`；每条信号一行 = 策略名 + `ACTION_DISPLAY` + `ACTION_EXPLAINS`
  + `since(state_since)`；`?strategy=` 命中的行高亮 1.2s（`--bg-soft`，不新增颜色）。
- 自取数据：`watch(() => props.product?.symbol)` 调 `getEngineDiagnosisForSymbol(symbol)`
  （**不是** `getEngineDiagnosis([symbol])`，那个参数是策略 code），
  与页面 `loadProduct` 并行，不阻塞资料渲染。
  两处形状差异须如实适配：`data` 是**单个 `DiagnosisItem`**（自己包成 `[data]` 再交给
  `toSignalFeedItems`）；`symbol=` 分支不经 `attach_state_since` ⇒ `state_since` 缺失，
  **不渲染「自 X 日起」**，不猜值。
  另：该分支的 `name` / `asset_type` 后端给空串（视图只传 `symbol`），前端用
  `product.display_name` 与 `product.asset_type` 覆盖后再展示。
- `useProductPageNav.ts` 的 `NAV_LABELS` 增 `"nav-signal": "策略信号"`；
  `nav-market-context` 仍未登记属既有状况，**不要顺手补**（`scan()` 会 DEV warn 并跳过）。

### 4.4 `?section=` 深链（`usePageNav`）

在 `UsePageNavOptions` 增一个**默认关闭**的选项：

```ts
sectionQuery?: string;   // 传 "section" 才启用
```

启用后：

1. `watch(() => route.query[sectionQuery])` → 记 `pendingSection`；
2. `watch(items)`（scan 结果）→ 目标 id 出现时 `goTo(id)`，消费后置 `consumed`，
   **不删 URL 参数**（保持可分享 / 可刷新），同一值不重复滚动；
   **短名归一**：query 写 `?section=signal`（语义短名），锚点 id 是 `nav-signal`
   ——`consumeSection` 在比对前补 `ANCHOR_PREFIX`（已带前缀的原样认），
   两种写法都命中；不归一就会「传了短名永远匹配不上、静默不滚」；
3. `onActivated` 时若 `consumed` 为空且 query 仍在 → 重新消费（keep-alive 场景）；
4. 目标始终不出现（区块未上线 / 品类不支持）→ 静默不滚，**不报错、不 toast**。

**为什么用 `watch(items)` 而不是 `setTimeout`**：区块是异步挂载的，`scan()` 由
MutationObserver 驱动（`usePageNav.ts:141-161`）；以「锚点真的出现了」为触发条件，
不依赖固定延时，也不与页面加载速度赛跑。

现有调用方（`asset/IntelligentAnalysis.vue`、`asset/ledgers/detail.vue`、
`asset/portfolio/detail.vue`）不传 `sectionQuery` ⇒ 行为零变化。

### 4.5 `/notifications` UI 重做

| 项 | 现在 | 改为 | 依据 |
|---|---|---|---|
| 行高 | 内容撑开，约 44-52px | 两行 56px（标题行 + 摘要行） | §7.3 |
| 焦点行 | `--brand-100` 整块 | `--bg-soft` + 左侧 2px `--brand-700` 竖条（`::before`） | §7.3 |
| 折叠后缀 | `+2` | `已折叠 3 次` | §8 |
| 批量按钮 | `全部标为已读` | `全部已读 {n}`（`n = readableCount`） | §8 |
| 确认 | 无标题分层 | 标题 `全部标为已读`，正文 `清掉 {n} 条提醒。{m} 件事待办不会被动。`（m=0 省略后半句），确认键 `清掉提醒` | §8 |
| 成功后 | 无反馈 | `ElMessage.success("已标为已读")` | §8 |
| 行内控件 | `✓` + 文档里的 `↺` / `⋯` | **只保留 `✓ 标为已读`**（仅 fyi 未读，hover 浮出） | 见下 |

**关于「标为未读 / ⋯」**：后端只有 `GET /notifications/`、`GET unread-count/`、
`PATCH <id>/read/`、`POST read-all/`，**没有标未读端点**。不做本地假装的「标为未读」
（刷新即回滚，是假功能），也不放 `⋯` 这种点开没有菜单的假控件。`notifications-ia.md` §7.3
的对应行同步修正。

**「已读」二字**：界面不用它描述**状态**（不说「未读 3 条」），只在**动作**里出现
（按钮、确认标题、回执）——与 §4 的口径一致。

### 4.6 策略配置页精简

只做减法，不动行为：

- 删掉与 `SectionHeader` 重复的页内 `h2` 与两段机制说明（合并为一句，放在诊断卡 `info` 里）；
- 删掉重复的「这是家庭级口径」两处（保留卡外那一处——`strategy-config.spec.ts` 钉着它）；
- **保留**：作用域切换与说明、`watch(() => route.query)` + `clearFocus` 深链（L214-222）、
  策略多选与状态筛选、四态渲染。

目标：`views/asset/strategy-config/index.vue` 316 → ≤300 行，且
`strategy-deeplink.spec.ts` / `strategy-config.spec.ts` / `strategy-signal-filter.spec.ts` 全绿。

---

## 5. 新增 / 修改文件与行数预算

| 文件 | 动作 | 行数约束 |
|---|---|---|
| `src/views/asset/strategy-config/components/strategySignalFeed.ts` | 新增（纯函数） | 129 行 |
| `src/views/asset/strategy-config/__tests__/strategySignalFeed.spec.ts` | 新增（9 例） | — |
| `src/composables/useStrategySignalFeed.ts` | 新增（三态 + 重试） | 67 行 |
| `src/composables/__tests__/useStrategySignalFeed.spec.ts` | 新增（6 例） | — |
| `src/views/notifications/components/NotificationSignalBlock.vue` | 新增（顶部区块） | 127 行（≤130） |
| `src/views/notifications/index.vue` | 改（接区块 + UI 对齐） | 274 → 300（≤400） |
| `src/views/notifications/composables/useNotificationCenter.ts` | 改（文案 / 回执） | 169 行（≤200） |
| `src/views/welcome/components/WelcomeSignalFeed.vue` | 新增 | 109 行（≤110） |
| `src/views/welcome/components/WelcomeFinanceFeed.vue` | 改（内容抽走） | 307 → 274 |
| `src/views/welcome/composables/useWelcomeData.ts` | 改（删 `homeFeed`） | 451 → 364（只减不增） |
| `src/views/welcome/index.vue` | 改（接信号 feed） | 156 → 162（远低 441 基线） |
| `src/views/product/components/ProductSignalSection.vue` | 新增 | 157 行（≤160） |
| `src/views/product/components/ProductDetailSections.vue` | 改（插一行） | +3 行 |
| `src/views/product/composables/useProductPageNav.ts` | 改（+标签 + `sectionQuery`） | 56 行 |
| `src/composables/usePageNav.ts` | 改（深链选项） | 410 行（≤470） |
| `src/views/asset/strategy-config/components/diagnosisModel.ts` | 改（`SIGNAL_FEED_TEXTS`） | 只增文案常量 |
| `src/views/asset/strategy-config/index.vue` | 改（精简注释） | 317 → 278（≤300） |

**门禁**：`views/product/detail.vue`（基线 428）与 `views/welcome/index.vue`（基线 441）
**一行都不能涨**；任何 `.vue` 超 400 行必须进 `scripts/vue-size-baseline.json`（本次不新增基线）。

---

## 6. 判据

### 6.1 单测（vitest）

| 文件 | 用例 |
|---|---|
| `views/asset/strategy-config/__tests__/strategySignalFeed.spec.ts` | ① `watch` / `data_sufficient=false` 被过滤；② 排序 sell→reduce→hold→buy；③ 同键去重；④ `limit` 截断且 `total` 正确；⑤ `productRoute` 成功 → 带 `section=signal&strategy=`；⑥ `bond` → 回退 `/asset/strategies?symbol=&strategy=`；⑦ 名称空回退 symbol |
| `composables/__tests__/useStrategySignalFeed.spec.ts` | ① 成功：带策略名、`emptyKind="none"`；② **失败：`error=true` 且 `emptyKind="none"`**（不得判成空态）；③ 无持仓 → `emptyKind="no-holdings"`；④ 全 watch → `emptyKind="no-signal"`；⑤ 策略名接口失败不影响条目（回退 code）；⑥ 重试成功后清 `error` |

### 6.2 e2e（Playwright）

| 文件 | 断言 |
|---|---|
| `e2e/notification-signal-feed.spec.ts` | 顶部区块在分段之前、只取 5 条并提示「另有 2 条」、不参与分段计数；点条目 URL 变为 `/{assetType}/{symbol}?section=signal&strategy=…`；接口 500 时显示 `暂时取不到策略信号` + `重试`，且**不出现**空态文案；两种空态（无持仓 / 全 watch）分开；焦点行 2px 竖条、折叠写「已折叠 n 次」、行内只留「标为已读」（无「标为未读」/ `⋯`）；批量按钮 `全部已读 n`、确认分层、成功后回执 `已标为已读` |
| `e2e/product-detail-signal-deeplink.spec.ts` | `#nav-signal` 紧跟 `#nav-pro`；只按 `symbol=` 取数（`strategy=` 为空）；直接打开 `?section=signal&strategy=` → 滚到区块、命中行带 `is-highlight`、不渲染「该状态自…起」；接口失败显示重试不出现空态；全 watch / 样本不足走空态；manager 品类整块不渲染 |
| `e2e/welcome-signal-feed.spec.ts` | 标题「策略信号」、取 3 条并提示「另有 1 条」、点行落到详情；接口失败显示重试且不出现空态文案（也不是旧版「数据加载中…」）；无持仓 / 全 watch 两种空态分开 |

### 6.3 必须保持全绿的既有判据

- `e2e/welcome-mental-account-layout.spec.ts`（1440×1000 右栏高度）
- `e2e/product-detail-page-nav.spec.ts`、`product-detail-sections-slim.spec.ts`、
  `product-detail-sections-stack-slim.spec.ts`
- `e2e/strategy-deeplink.spec.ts`、`strategy-config.spec.ts`、`strategy-signal-filter.spec.ts`
- `utils/__tests__/notificationDisplay.spec.ts`（`segmentOf` / `toListItem` 语义不变）

### 6.4 静态守卫

```bash
cd frontend
node ../scripts/check_vue_size.mjs --threshold 400 --mode fail --baseline ../scripts/vue-size-baseline.json
node ../scripts/guard_offline_icon_prefixes.mjs
node ../scripts/guard_ts_any.mjs
pnpm typecheck && pnpm lint
cd ..
python scripts/guard_segmented.py
python scripts/guard_price_precision.mjs
python scripts/guard_user_facing_copy.py
python scripts/check_design_doc_index.py
```

---

## 7. 风险与回滚

| 风险 | 处置 |
|---|---|
| 家庭持仓多时 `diagnosis` 慢（30s 超时） | 三处都是独立区块 + 独立 loading，不阻塞首屏；首页 3 条、消息中心 5 条封顶 |
| 首页首屏多一个请求 | 与现有 `onMounted` 并行发起，不 `await` 在关键路径；失败只影响本卡 |
| 深链滚动与 keep-alive 冲突 | `pendingSection` + `consumed` 标记；`onActivated` 重新消费；目标不存在则静默 |
| 条件渲染导致导航项抖动 | `ProductSignalSection` 有 symbol 即渲染，空态也在 |
| 文案与后端契约漂移 | 契约词只读 `ACTION_LABELS`；显示词只读 `ACTION_DISPLAY`；不新增同义字符串 |

**回滚**：纯前端改动，单 PR revert 即恢复；无迁移、无数据写入、无端点变更。
`message_specs` 与通知表**未触碰**。

---

## 8. 明确不做

- 不新增「标为未读」端点，不做本地假装的未读；
- 不把策略信号写进 `notifications` 表（会与跃迁消息重复计数）；
- 不在首页/消息中心做「忽略这条信号」（需要持久化，属另一件事）；
- 不改 `STRATEGY_SIGNAL.action_path`（跃迁消息的落地页仍是策略配置页）；
- 不做信号历史曲线 / 回看（属 Pro 面板 Phase 2+，见 `docs/design/index.md` 的 `#19` 口径）。
