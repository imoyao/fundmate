# 行为画像「卖出时机」重设计：拆分布 + 基准日显性化 + 口径浮层

- 日期：2026-12-10
- worktree：`D:/codes/fundmate-strategy-metrics`，分支 `feat/strategy-metrics-redesign`，基线 `dev@4127aadd3`
- 上游：`docs/design/strategy-signal-alert-design.md`（诊断页既有设计）、`docs/working-notes/strategy-diagnosis-alert-prd-2026-12-01.md`（PRD，文案出口规则沿用）
- 范围：只动「行为画像」的 `early_exit_cost` 一族指标与其展示层；诊断信号、筛选、预警链路零改动

---

## 0. 四个「问题已实证、方案定死」的结论

| # | 问题（用户实证） | 结论 | 一句话理由 |
|---|---|---|---|
| 1 | 「不可能所有产品都卖错」——单一加总数 `-435871.36 元` 掩盖正负分布 | summary **拆双正数**：「躲过下跌 ¥X（n 笔）· 少赚 ¥Y（m 笔）」+ 净效果一行；带符号原值只留在后端契约 | 单数是"失真源"不是"展示问题"：正负笔相抵后，用户既看不到"卖对了 14 笔"，也看不到"卖错了 3 笔"。方向词 + 恒正金额消除「负号=亏钱」的双反直觉 |
| 2 | 「从什么时候不卖没有评判标准」——基准日其实存在但 UI 没显示 | 口径说明写明 **基准日 = 最后净值日（具体日期）**，日期来自新增 `summary.early_exit_split.window_end` | `behavior_profile.py` L395 的 `last_nav` 就是基准，`evidence.last_nav_date` 每标的都算了，只是没透出到总览。不是没有标准，是标准不可见 |
| 3 | 点击 "?" 后整页错位 | `MetricLabel` 解释从**布局流内撑行**（`flex: 1 1 100%`）改为 **Teleport 浮层**（脱离文档流，不推挤任何内容） | 错位根因唯一且确定：解释 span 参与父级 flex-wrap 布局，展开即把同行后续项与下方内容整体挤下去。浮层是唯一不引起 reflow 的形态 |
| 4 | 逐笔明细（点开看 Top 最对/最错）要不要做 | **本期不做**。总览拆分已能回答「是不是全卖错了」；pair 级接口留二期 | 拆分后用户可自行对照各标的行的方向数；为它新开接口的成本（route + N 项序列化 + 测试）与本期的判断问题不匹配 |

---

## 1. 背景与实证

### 1.1 用户的三个质疑（2026-12-10，真机截图）

1. 「你说"我不卖的话是赚了多少钱"，结论模糊，从什么时候不卖没有评判标准」；
2. 「不可能所有产品都卖错——结论太简单粗暴」；
3. 「点击 "?" 之后页面错位」。

### 1.2 代码核实（基线 dev@4127aadd3）

`behavior_profile.py` L392-395（逐标的）：

```python
# 4) 提前卖出的机会成本：卖出的份额持有到最后一个净值日能多赚/少亏多少
if last_nav is not None:
    early_cost = round(sum((last_nav - s.price) * s.quantity for _, s in pairs), 2)
```

`diagnosis.py` L276 / L289（总览）：`costs = [float(p['early_exit_cost']) ...]` → `round(sum(costs), 2)`。

**口径核实结论**：

- 基准存在：**最后净值日**（≈今天），FIFO 配对的每笔已卖出份额按「卖出价 vs 基准日净值」逐笔计差、按份额加权求和；
- `-435871.36` 的真实含义是**卖出总体上躲过了约 43.6 万的下跌**（卖对了），不是亏了 43 万；
- 但单笔必然有正有负：正 = 卖后涨了（少赚），负 = 卖后跌了（躲过）。**加总抹掉了这个分布**——用户的三条质疑在展示层全部成立。

### 1.3 UI 错位根因（唯一，已定位）

`MetricLabel.vue` L21-23：解释文字 `span.metric-label__explain` 用 `flex: 1 1 100%` 渲染在 `.metric-label`（inline-flex + wrap）内部。展开时它撑满整行宽度，把父级 flex 行（`BehaviorOverviewBar` 的 `__meta`、`DiagnosisSignalList` 的 `__behavior`、信号胶囊）后续项全部挤下去，下方内容随 reflow 跳动。`DiagnosisSignalList.vue` 的列表容器还有 `max-height: 320px; overflow-y: auto`，任何"布局流内展开"都会连带滚动位置变化——**修解释的样式救不了滚动容器，必须脱离文档流**。

---

## 2. 后端方案

### 2.1 逐标的：拆分字段进 `BehaviorProfile`（`behavior_profile.py`）

第 4 项计算改为遍历一次 pairs 顺手分桶，**不新增循环**：

```python
# 4) 卖出时机：按「卖出价 vs 最后净值」逐笔分桶（正=卖后涨=少赚；负=卖后跌=躲过）
deltas = [(last_nav - s.price) * s.quantity for _, s in pairs] if last_nav is not None else []
early_cost = round(sum(deltas), 2) if deltas else None
```

`BehaviorProfile` 新增 4 个字段（`to_dict` 同步）：

| 字段 | 类型 | 口径 |
|---|---|---|
| `early_exit_dodge_amount` | `float \| None` | 躲过金额（正数）：`-Σ delta` over `delta < 0`；无配对卖出为 `None` |
| `early_exit_dodge_count` | `int \| None` | `delta < 0` 的卖出笔数 |
| `early_exit_gain_amount` | `float \| None` | 少赚金额（正数）：`Σ delta` over `delta > 0` |
| `early_exit_gain_count` | `int \| None` | `delta > 0` 的卖出笔数 |

- `delta == 0`（卖价恰等于基准净值）不计入任何一侧，也不计入任何一笔——两侧 count 之和可以小于 `closed_pairs`，这是口径而非 bug（docstring 注明）；
- `early_exit_cost`（带符号）**保留原样**：它是已发布的后端契约字段，前端类型注释里"可能为负、如实显示"的语义不变。展示层不再消费它做主展示（见 §3.2），但契约不删；
- `evidence` 已有 `last_nav_date`，不动。

### 2.2 总览：拆分聚合走独立纯函数（`diagnosis.py` 增量 ≤ 2 行）

`diagnosis.py` 是 299 行 / max_cc 20 的零余量冻结文件。**拆分聚合不写进 `_summarize`**，放 `behavior_profile.py` 新增纯函数：

```python
def early_exit_split_summary(profiles: Sequence[Mapping[str, object]]) -> dict:
    """总览卖出时机拆分：躲过/少赚两侧各自求和与计笔，基准日取有卖出标的的最后净值日最大值。"""
```

- 输入就是 `_summarize` 已经筛好的 `scored` 列表（`diagnosis.py` 里**只加一行** `summary.update(early_exit_split_summary(scored))` 与 `_empty_summary` 一个 `'early_exit_split': None` 键）；
- 输出：

```python
{
    'dodge_amount': float,   # Σ early_exit_dodge_amount（恒 ≥ 0）
    'dodge_count': int,
    'gain_amount': float,    # Σ early_exit_gain_amount（恒 ≥ 0）
    'gain_count': int,
    'window_end': str,       # 有配对卖出的 profiles 的 evidence.last_nav_date 最大值，ISO 日期
}
```

- 全部标的无配对卖出 ⇒ 返回 `None`（诚实降级，`summary['early_exit_split'] = None`），前端显示「—」；
- `total_early_exit_cost` 契约字段照旧产出，净效果由前端用两侧金额相抵得出（差值与它恒相等，等值性进后端测试断言）。

### 2.3 不改的

`signal_alerts.py`（消息正文不含该指标，已 grep 确认）、`data_provider.py`、路由层、DB（无迁移）、`ACTION_LABELS` / 预警文案契约（`test_signal_alerts_copy.py` 不受影响）。

---

## 3. 前端方案（判据：符合人类使用直觉）

### 3.1 类型与文案（`api/strategyEngine.ts` + `diagnosisModel.ts`）

`BehaviorData['summary']` 新增：

```ts
early_exit_split: {
  dodge_amount: number;   // 躲过下跌，元，恒 ≥ 0
  dodge_count: number;
  gain_amount: number;    // 少赚，元，恒 ≥ 0
  gain_count: number;
  window_end: string;     // 基准日 YYYY-MM-DD
} | null;
```

文案唯一出口 `diagnosisModel.ts` 的改动（PRD 4.3 规则不变：所有中文只在这个文件）：

| 键 | 旧 | 新 |
|---|---|---|
| `METRIC_LABELS.early_exit_cost` | `早卖的得失` | `卖出时机` |
| `METRIC_EXPLAINS.early_exit_cost` | `每笔卖出到今天的涨跌×份额加总；负数=卖后跌了，躲过损失` | 静态口径一句 + **动态基准日行**（见 §3.3 浮层结构）。「≤40 字」约束对本条放宽到 ≤60 字（浮层两段承载，不再挤单行） |
| 新增 `EARLY_EXIT_LABELS` | — | `dodge: '躲过下跌'`、`gain: '少赚'`、`netPrefix: '净效果'`、`basisNote: (day) => \`基准日 ${day} 净值\`` |
| `formatSignedMoney` | 保留 | 只用于「净效果」与兼容场景；主展示改用新 `formatCnyAmount` |

`formatCnyAmount`（新，`diagnosisModel.ts`）：**恒正、无符号**；`≥ 100000` 显示 `¥43.6 万`（一位小数），`< 100000` 显示千分位全数（`¥82,300`）；完整数字放浮层/`title`。理由：中文语境「万」比六位数字直观，而 `-435871.36` 这种"长负数"正是本次误读的放大器。

### 3.2 展示规则（总览「卖出时机」卡与逐标的行同一套）

`early_exit_split === null` 或两侧 count 皆为 0 ⇒ 整卡显示「—」，附一句「还没有已配对的卖出记录」（不显示 ¥0，不显示两侧空壳）。其余按侧展示：

| 数据形态 | 展示 |
|---|---|
| 只躲过（gain_count == 0） | `躲过下跌 ¥X（n 笔）` |
| 只少赚（dodge_count == 0） | `少赚 ¥Y（m 笔）` |
| 两侧都有 | `躲过下跌 ¥X（n 笔）· 少赚 ¥Y（m 笔）`，下一行 `净效果：整体少亏 ¥Z` / `整体少赚 ¥Z`（Z = gain − dodge，方向随符号，Z==0 显「整体持平」） |
| 逐标的行 | 同一套方向词；该标的某侧为 0 就不渲染该侧，`None` 显「—」 |

**禁则**：任何位置不再出现"带符号负数金额"；「躲过下跌 / 少赚」是**事实陈述**（历史已发生），不构成建议（合规红线 `contracts.py` 不受影响）；两侧不引入涨跌红绿——本页既有设计明确「刻意不用涨跌红绿，避免被读成盈亏」，方向语义已由文字承载。

### 3.3 `MetricLabel`：布局流内撑行 → Teleport 浮层

结构（`MetricLabel.vue` 重写，对外 props/插槽契约不变，`BehaviorOverviewBar` / `DiagnosisSignalList` 调用处零改动）：

- 点 "?" 打开 `Teleport to body` 的浮层：`position: fixed`，锚点 = 按钮 `getBoundingClientRect()`，出现在按钮正下方（底边溢出视口时翻转到上方）；宽 `max-width: 320px; min-width: 220px`；
- **打开即独占**：模块级单例状态，打开一个自动关掉上一个（同页十几个 "?" 不会叠罗汉）；
- 关闭三通道：`Escape`、点击浮层外任意处、锚点滚动出视口（`scroll` 监听 `{ capture: true }`，滚动即关——移动端最直觉，浮层不跟着跑）；
- 可达性保留并升级：按钮 `aria-expanded` + `aria-controls`，浮层 `role="tooltip"` + `aria-describedby` 回指；聚焦不移入浮层（纯展示文本，不是对话框）；
- 浮层内容两段：静态口径一句（`METRIC_EXPLAINS`）+ 动态行（如 `基准日 2026-12-10 净值`，由调用方经新 prop `explainNote` 传入；无则不渲染）；
- 旧的内联 `span.metric-label__explain` 与 `flex: 1 1 100%` 规则**删除**——它就是错位源，不允许以"兼容模式"存活。

### 3.4 布局：总览横条 → 指标卡网格（`BehaviorOverviewBar.vue`）

- 上排 4 张等宽小卡（`grid-template-columns: repeat(4, minmax(0, 1fr))`，窄屏折 2×2）：`你实际在怎么做` / `平均拿了几天` / `追高买入的比例` / `拿住不动差多少`——标签上、数值下，`tabular-nums`，互不挤压；
- 下排一张通栏卡：`卖出时机（共 n+m 笔已配对卖出）` + 两侧方向数 + 净效果 + `基准日 X 净值 · 全量口径`；
- 金额全部走 `formatCnyAmount`；`（全量口径）` 注记语义不变（PRD 6.5：不随筛选重算）；
- 逐标的行（`DiagnosisSignalList.vue` 的 `__behavior` 段）同步改 4 列小网格：`买卖笔数 / 平均持有 / 追高买入 / 卖出时机`，替代现在"点号连缀的长条"；信号行、胶囊、reason 布局不动。

---

## 4. 体量守卫影响（提前申报，不留惊吓）

| 文件 | 现状 | 预期 | 说明 |
|---|---|---|---|
| `diagnosis.py` | 299 行 / max_cc 20（零余量） | +2 行（update 一行 + empty 键一行），cc 不增 | 拆分计算全部外置到 `behavior_profile.early_exit_split_summary`，这是"复用同口径实现"而非"自写 + 重取基线" |
| `behavior_profile.py` | 453 行 | +25 行左右（4 字段 + 分桶 + 纯函数） | 第 4 项计算原地改造，不新增循环；基线按 PR 实测更新 |
| `MetricLabel.vue` | 98 行 | 约 +60（Teleport + 定位 + 关闭通道） | 组件非整屏，`check_vue_size --threshold 400` 内 |
| `BehaviorOverviewBar.vue` / `DiagnosisSignalList.vue` | 143 / 365 行 | 各 ±20 | 网格化替换长条；`DiagnosisSignalList` 注意 `check_view_thickness` 只看视图层 `commit`（零容忍，本改动不涉及） |

三守卫基线随 PR 一次性更新并在 body 写明理由；`vue_size` 命令必带 `--threshold 400 --mode fail --baseline`。

---

## 5. 测试与验收判据（PR body「验收标准」直接取用）

| # | 判据 |
|---|---|
| 1 | 后端单测：`early_exit_split_summary` 三态——两侧混合（`dodge+gain == |total_early_exit_cost|` 等值断言）、单侧、无配对卖出返回 `None`；`delta == 0` 不计入任何一侧 |
| 2 | 后端单测：`delta == 0` 的卖出对不影响 dodge/gain 两个 count（口径钉住） |
| 3 | 前端单测：`diagnosisFilter.spec.ts` 契约更新——`METRIC_LABELS.early_exit_cost === '卖出时机'`；`split === null` 渲染「—」而非 ¥0 |
| 4 | **错位修复必败验证**：e2e 断言"点击 ? 后，相邻后续元素的 `boundingClientRect.top` 不变"——先在旧实现上跑，确认失败（布局流撑行必推移），再上浮层转绿 |
| 5 | e2e：浮层 `Escape` / 点外部 / 滚动三条关闭通道各断言一次；同页第二个 "?" 打开时第一个关闭 |
| 6 | e2e：总览卡断言「躲过下跌 ¥43.6 万（14 笔）」形态渲染（mock 双侧数据），且页面上 `grep` 不到 `-435871` 形态的裸负数 |
| 7 | 中文输出强制 UTF-8（GBK 让否定断言恒真）；断言不用全文 `includes` 喂假绿 |

二期（不在本 PR）：pair 级「最对/最错 Top N」明细接口与浮层内逐笔列表。

---

## 6. 分期与提交切分

1. **P1（本 PR）**：后端拆分字段 + 纯函数与单测 → 前端类型/文案/展示规则 → `MetricLabel` 浮层 → 网格化布局 + e2e。一个 PR 内按此顺序提交，后端先行（前端类型依赖契约落地）。
2. **P2（另开卡）**：逐笔明细接口 + 浮层内 Top N 列表；与「收益归因」工作线合流时再定优先级。
