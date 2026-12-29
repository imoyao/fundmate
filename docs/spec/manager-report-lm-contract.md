---
title: 经理研究报告 LM 判断层输出契约（manager-report-lm-contract）
---

# 经理研究报告 LM 判断层输出契约（#4066 后续）

> 状态：**契约 v2（2026-12-28 落地，#4166）**。与 `manager-report-series.md`（图表序列）、`manager-deep-analysis-caliber.md`（事实层口径）并列。
> v1（2026-12-27，#4148）已落地并随 `lm-v2` 运行；v2 把叙事从「六节解释」升级为**决策导向报告的结论骨架**，事实退为证据层，运行口径 `contract_version='v2'` / `prompt_version='lm-v5'`（v2 初版为 `lm-v3`，#4205 优化后升 `lm-v4`，#4208 升 `lm-v5`）。

## 1. 边界：三层各管什么

| 层 | 现有载体 | 本契约约束 |
|---|---|---|
| **事实层** | `GET /api/products/manager-deep-analysis/` → fact bundle（`manager_deep_analysis._assemble`，含 P0 六维度 `holdings_detail` / `scale_capacity` / `holder_structure` / `profit_fees` / `peer_quantiles` / `evidence_anchors`） | **唯一数字真相源**；LM 不得新增、改写或推导新数字 |
| **LM 判断层** | 本契约（结构化 JSON v2） | 报告**主干**：七段结论骨架 + 分项判断 + 改判条件 + 关键数字；不产数字、不产 HTML、不产排版；每个判断必须挂 `fact_refs` 且至少命中一个实际证据值 |
| **渲染层** | 报告页（Vue） / 单文件 HTML | 按 `audience` 决定是否渲染 `representative_products`；QC 不过则不渲染 LM 层、降级回事实层 |

- 确定性结论层（`manager_conclusion` 三档、`manager_review_conditions`）**仍不由 LM 替代**：它作为证据输入之一，LM 在其上展开两层判断（经理能力 / 当下买点）。`conclusion.tier == 'skip'` 时不得给倾向性代表作（沿用 QC2）。
- **明确拆两层**：`verdict.manager_ability`（经理能力层）与 `verdict.entry_timing`（当下买点层）**分字段**陈述，不得混成一句；两层各自挂 `fact_refs`。
- 结论结构**不出现回避式表述**（负面案例 / 应回避 / 按需求选产品），也不出现操作指令式买卖措辞（§2.1 禁用词，见 §4 QC3）。
- LM 不写 `research_material` / `research_snapshot`，不新增任何上游 MCP 调用。

## 2. 输入与缓存键

- **输入**：`fact_bundle`（`manager-deep-analysis` 的 `data`）+ `legs` + `prompt_version` + `fact_fingerprint`。
  - `fact_fingerprint` 须原样回显，供质检比对。
  - P0 维度中 `coverage='unavailable'` / `partial` 的块是**合法事实**：LM 只能照实引用其 `reason` / `coverage` 写明局限（放 `caveats`），不得补写推断。
- **缓存键**：`(mgr_code, legs, fact_fingerprint, prompt_version)`，与事实层缓存彻底分离。
  - `prompt_version` 常量 `lm-v5`（`manager_narrative.PROMPT_VERSION`）；`contract_version` 同步升为 `v2`。改 system prompt、字段、质检规则任一须 bump；`lm-v4` 旧缓存自然失效。
  - `lm-v4`（#4205）两项契约侧优化（不放宽 QC）：① 输入附紧凑合法路径索引 `fact_ref_path_hint`（非数组叶子全列 + 数组折叠 `[i]=min..max`，仅在预算有余量时附加、绝不触发截断），`parse_narrative` 在质检前对 `fact_refs` 做**保守纠偏**（仅「顶层名/层级写错」的唯一后缀匹配，多候选/空路径/下标越界一律不纠偏，纠偏后仍走完整质检）；② `BANNED_PATTERNS` 的 `加仓|减仓|建仓` 裸词命中，若属客观描述/引用事实包字段（复合词「增减仓」、后接客观名词后缀、引号内原样命中事实包字符串取值）则豁免，操作指令式措辞仍拦截。
  - `lm-v5`（#4208）：① 提示词补 `block` 统一形态定义（`{"text", "fact_refs"}` 对象）并明确**禁止写成纯字符串**（根因：此前结构段只写了 `block` 占位、未定义形态）；② `parse_narrative` 在质检前对已知 `_Block` 槽位做**无损**形状归一——仅当字符串内容是完整 block JSON 对象时还原为对象，纯字符串（缺 `fact_refs`）原样交 QC 拒绝，不编造证据锚点、不放宽任何判据。
  - `prompt_version` 不并入 fact fingerprint；`audience` 不进生成、不进缓存键。
- **生成预算**：沿用 `call_llm` + `user_llm_scope(allow_text=True)`（BYOK 优先、失败 fail-loud）与独立 feature 配额 `manager_narrative`。

## 3. 输出 JSON（contract_version = `v2` / `prompt_version = lm-v5`）

只输出**一个 JSON 对象**：无 Markdown 围栏、无解释文字、禁止多余字段（pydantic `extra='forbid'`）。

### 3.1 七段结论骨架（必填）

| 字段 | 类型 | 对应参考结构 | 约束 |
|---|---|---|---|
| `thesis` | block | **我的思路** | 研究视角与取舍逻辑（为何从能力/买点两层看），至少 1 条 `fact_refs` |
| `verdict.manager_ability` | block | **总判断 · 经理能力层** | 能力证据（超额、显著性、回撤、持仓/风格等），不混入买点判断 |
| `verdict.entry_timing` | block | **总判断 · 当下买点层** | 当下介入条件/位置判断（估值、回撤位置、规模容量、信号触发等），不写操作指令 |
| `verdict.overall` | block | **总判断 · 一句结论** | 两层合起来的总判断，不与 `conclusion.tier` 矛盾 |
| `approach.primary_direction` | block | **怎么做 · 首选方向** | 首选方向/产品类型的理由（**不写 fund_code**；具体代表作在私人决策卡 `representative_products`） |
| `approach.rhythm` | block | **怎么做 · 节奏** | 推进节奏与前提条件（不含「分批买入/建仓/加仓」等禁用词、不写仓位数字） |
| `expectation.return_range` | block | **期待 · 收益区间** | 收益预期区间（数字只能来自事实层，如 α 收缩区间 / 历史年度区间） |
| `expectation.risk_range` | block | **期待 · 风险区间** | 风险预期区间（最大回撤、波动、深跌锚点等） |
| `dimension_judgements[]` | dimension_judgement[] | **分项判断四要素** | 1~3 项（`MAX_DIMENSIONS = 3`）；每项含 `key` / `label` / `scale` / `why_include` / `why_limit` / `when_adjust` |
| `falsifiable_conditions[]` | falsifiable_condition[] | **何时改判** | ≥1 条；`condition` 写触发信号、`invalidates` 写改判结果 |
| `key_numbers[]` | key_number[] | **关键数字一览** | ≥1 条、≤ `MAX_KEY_NUMBERS = 8`；`label` + `value`（展示数字串）+ `fact_refs` |

**block**：`{text: string(非空), fact_refs: string[](至少 1)}`。
**dimension_judgement**：`{key: snake_case, label: 非空, scale: 'core'|'satellite'|'watch', why_include: block, why_limit: block, when_adjust: block}`。
- `scale` 是**相对角色刻度**（`core` 核心仓 / `satellite` 卫星仓 / `watch` 观察仓），表达配置角色而非仓位比例——不写「买多少」。
- `why_include`（为什么配）/ `why_limit`（为什么不多配）/ `when_adjust`（何时调整）。
**falsifiable_condition**：`{key: snake_case, condition: 非空, invalidates: 非空, fact_refs[]}`（不再重复 `text` 包装）。
**key_number**：`{label: 非空, value: 非空字符串, fact_refs[]}`；`value` 中的每个数字 token 同样过 QC1 数字锚定。

### 3.2 可选字段（沿用 / 演进）

| 字段 | 类型 | 约束 |
|---|---|---|
| `representative_products` | object | **仅私人决策卡可渲染**（§6）；`by_direction[].direction ∈ dimension_judgements[].key`；每方向 ≤1 主推 + 1 备选；`excluded[]`；`conclusion.tier='skip'` 时不得给 |
| `sections[]` | section_block | 可选：现有 6 分析区（`verdict/return/drawdown/timing/source/review`）的注解，同 id 至多一条；P2 页面改版后可淡出 |
| `chart_bindings[]` | chart_binding | 可选：`section` 为上述 6 区之一、`chart ∈ {nav, drawdown, rolling_excess, annual, quadrants}`；同 section 至多一条 |
| `caveats[]` | string[] | 可选：数据边界/降级说明；**P0 中 `coverage=unavailable/partial` 的维度**须在相关处如实写明局限；受同样禁用词约束 |

**product_pick**：`{fund_code: 6 位数字, reason(非空), fact_refs[]}`；`direction_picks`：`{direction, primary, backup?}`；`excluded`：`{fund_code, reason, fact_refs[]}`。

### 3.3 示例（结构示意）

```json
{
  "contract_version": "v2",
  "prompt_version": "lm-v5",
  "mgr_code": "5cce9e0ed351",
  "legs": "default",
  "fact_fingerprint": "<sha256>",
  "thesis": {
    "text": "先看能力是否被证据支持，再看当下买点是否处于有利区间，两层分开判断。",
    "fact_refs": ["attribution.alpha_annual", "drawdown.max_drawdown"]
  },
  "verdict": {
    "manager_ability": {
      "text": "任职窗口年化 α 12.34%（t = 2.56），超额有统计支持，但回撤 -21.5%。",
      "fact_refs": ["attribution.alpha_annual", "attribution.alpha_t", "drawdown.max_drawdown"]
    },
    "entry_timing": {
      "text": "规模处于同市值档 P85，容量约束信号已触发，当下并非有利介入位置。",
      "fact_refs": ["scale.scale_percentile.percentile", "scale_capacity.capacity_signals.0.triggered"]
    },
    "overall": {
      "text": "能力层成立、买点层不占优，先留在观察名单等容量信号回落。",
      "fact_refs": ["conclusion.tier", "scale_capacity.capacity_note"]
    }
  },
  "approach": {
    "primary_direction": {
      "text": "优先看与其风格暴露一致、且规模未过载的同风格方向。",
      "fact_refs": ["attribution.betas.style", "peer_quantiles.metrics.size.percentile"]
    },
    "rhythm": {
      "text": "规模分位回到阈值以内、滚动 α 未继续走低，再提高关注度。",
      "fact_refs": ["scale_capacity.capacity_signals.0.threshold", "scale_trend.points.5.rolling_alpha_annual"]
    }
  },
  "expectation": {
    "return_range": {
      "text": "α 后验区间约 -1.2% 到 9.8%/年，收益预期不应当作确定值。",
      "fact_refs": ["attribution.shrinkage.low_annual", "attribution.shrinkage.high_annual"]
    },
    "risk_range": {
      "text": "历史最大回撤 -21.5%，深跌锚点触发后仍可能继续下探。",
      "fact_refs": ["drawdown.max_drawdown", "drawdown.anchor.further_drawdown"]
    }
  },
  "dimension_judgements": [
    {
      "key": "core_holding",
      "label": "核心仓方向",
      "scale": "satellite",
      "why_include": {"text": "超额有显著性且风格暴露清晰。", "fact_refs": ["attribution.alpha_t", "attribution.betas.style"]},
      "why_limit": {"text": "规模分位偏高，容量约束限制可承载体量。", "fact_refs": ["scale.scale_percentile.percentile"]},
      "when_adjust": {"text": "连续两季跑输基准时下调判断。", "fact_refs": ["review_conditions.downgrade.signals.0.criterion"]}
    }
  ],
  "falsifiable_conditions": [
    {
      "key": "underperform_two_quarters",
      "condition": "连续两季跑输基准 5%",
      "invalidates": "「超额来自风格轮动」判断作废，需要重看",
      "fact_refs": ["review_conditions.downgrade.signals.0.criterion"]
    }
  ],
  "key_numbers": [
    {"label": "年化 α", "value": "12.34%", "fact_refs": ["attribution.alpha_annual"]},
    {"label": "最大回撤", "value": "-21.5%", "fact_refs": ["drawdown.max_drawdown"]}
  ],
  "representative_products": {
    "by_direction": [
      {
        "direction": "core_holding",
        "primary": {"fund_code": "005827", "reason": "该经理任职最久的在管产品", "fact_refs": ["subject.fund_code"]}
      }
    ],
    "excluded": []
  },
  "caveats": ["持有人结构与利润表数据未接入，相关结论未展开。"]
}
```

> 示例中的数字/代码仅示意格式；真实输出必须逐项命中 fact bundle（§4 QC1）。
> 方向标签体系不预先写死枚举，但 `dimension_judgements[].key` 必须稳定 snake_case，且 `representative_products.by_direction[].direction` 必须命中它。

## 4. 质检三道（机器可判，`manager_narrative.validate_narrative`）

任一不过 ⇒ **整份丢弃**，不半渲染、不自动二次改写。

| 编号 | 判据 | 机器判定 |
|---|---|---|
| **QC1** | 数字必须命中 fact bundle；`fact_refs` 必须可解析 | ① 扫所有 LM 文本字段（含 `thesis` / `verdict.*` / `approach.*` / `expectation.*` / `dimension_judgements[]` 三个 block 与 label / `falsifiable_conditions[]` / `key_numbers[].label+value` / `sections` / `caveats` / `chart_bindings[].note`）里的数字 token，须与 fact bundle 数值在四舍五入精度内一致；② 所有 `fact_refs` 按点分路径解析到 fact bundle 实际值 |
| **QC2** | 结论与分项判断 / 失效条件 / 代表作不自相矛盾 | ① `dimension_judgements[].key` 不重复且 1~3 个、`scale` 合法；② `representative_products`：`direction` 必须命中 `dimension_judgements[].key`、方向 ≤3、主推/备选/排除 `fund_code` 互斥且不重复、`by_direction` 非空；③ `conclusion.tier == 'skip'` 时不得给倾向性代表作；④ `sections[].id` 合法且不重复（若给）、`chart_bindings` 的 section/chart 在允许集合内且 section 不重复；⑤ **代表作在线核对（#4157）**：主推/备选命中 `manager_funds.active_codes`、排除项命中 `known_codes`，清单缺失/为空 fail-closed |
| **QC3** | 必带「什么情况下判断错了」、证据锚点须实在、不得出现禁用/回避措辞 | ① `falsifiable_conditions` ≥1 条，`condition` / `invalidates` 非空；② 所有文本字段过 `BANNED_PATTERNS`（买多少 / 怎么买 / 操作指令式买哪个）与 `EVASIVE_PATTERNS`（负面案例 / 应回避 / 按需求选产品）；③ **证据锚点校验（v2 新增）**：每个判断块（`thesis`、`verdict.*`、`approach.*`、`expectation.*`、每个 `dimension_judgements[]` 的三个 block、每条 `falsifiable_condition`、每条 `key_number`）的 `fact_refs` 里**至少有一条**解析结果是非空**证据值**——标量/非空字符串，或 `evidence_anchors.anchors[i]` 的引句字段；解析到 `null`、空串、dict/list 容器都不算锚点（防止拿整块 dict 或空占位充数） |

补充规则：
- schema 层 pydantic `extra='forbid'`：多输出/缺字段/类型不对直接判不过，不静默丢弃未知字段。
- 每个 block 至少 1 条 `fact_refs`（schema 层 `min_length=1`），且受 QC3 证据锚点约束。
- 数值来源提示：事实层百分比字段以百分点数字存放（`alpha_annual = 12.34` 表示 12.34%），校验器兼容 `0.1234 ↔ 12.34%`。
- `key_numbers[].value` 只做展示用；若为纯文本（无数字）仍须有 `fact_refs` 且过证据锚点。

## 5. 生成提示词边界（写作规范）

- system prompt 必须包含：三层分工；**七段结论骨架字段 schema**；两层分离（经理能力 / 当下买点）；`fact_refs` 路径要求与证据锚点要求；`key_numbers` 数字必须来自事实包；禁写措辞（含回避式表述）；可证伪条件必须给；不得发明数字；不得输出 HTML/Markdown 排版；不得写「买多少 / 怎么买 / 买哪个」；`coverage=unavailable/partial` 的维度必须如实说明局限、不得补写推断。
- 输入只喂 `fact_bundle`（含 P0 六维度的 `coverage`/`reason`/原文锚点）+ fingerprint + legs + prompt_version，不喂用户私有数据、不喂研究档案。
- 模型输出先解析 JSON 再过 §4 质检；解析失败或 QC 不过 → 记录原因并降级（不渲染 LM 层）。
- 不调外部检索/不联网核验；无数据项照实说「数据不足」，不编造。

## 6. 权限分层渲染

| 渲染态 | 可见字段 |
|---|---|
| 公开态（`audience='public'`） | `thesis / verdict / approach / expectation / dimension_judgements / falsifiable_conditions / key_numbers / sections / chart_bindings / caveats`（即全部骨架字段）；**`representative_products` 置为 `null`**（不出现具体 6 位基金代码推荐） |
| 私人决策卡（`audience='private'`） | 全部字段，含 `representative_products`（按 `dimension_judgements[].key` 匹配的首选/备选 + 排除说明） |

- 两档都不写操作指令式措辞；渲染前统一调用 `manager_narrative.strip_for_audience(payload, audience)`，禁止各页自行裁剪。
- 公开态口吻保持克制：可写「能力层/买点层是否成立」，不写「现在马上买/建议买入」。
- `manager_decision_card_access.require_private_access` 仍是三处 `private` 出口的唯一放行守卫（#4157 不变）。

## 7. 验收判据（本契约的测试）

- `backend/tests/services/test_manager_narrative.py` v2 覆盖：合法七段样本通过；未知 `fact_ref` 判不过；编造数字判不过；禁用措辞与回避式表述判不过；缺可证伪条件判不过；`key_numbers` 数字未命中判不过；方向/产品数量与互斥判不过；`direction` 不在 `dimension_judgements` 判不过；`conclusion.tier='skip'` + 代表作判不过；**证据锚点缺失（只挂 null / 空 / dict / list）判不过**；`prompt_version`/fingerprint/mgr_code 不一致判不过；未知字段判不过；`parse_narrative` 不让 QC 不过的输出通过；`strip_for_audience` 公开态剔除代表作、私人态保留、未知 audience 抛错。
- 渲染层测试（单文件 HTML / Vue 报告页）：v2 骨架渲染、公开态无代表作代码、降级回事实层。
- 真库生成 2 份新叙事人工核对结构（能力/买点两层、七段齐全、证据锚点可追溯、局限如实）。
- `docs/spec/decisions.md` 补 v2 决策条目；`docs/spec/index.md` 登记保持不变。

## 8. 实施进度

- v1（#4148 / #4150 / #4154 / #4157）已落地并收口，运行口径 `contract_version=v1` / `prompt_version=lm-v2`。
- v2（#4166）已落地：`manager_narrative` 契约模型与 QC（含证据锚点/回避式表述）、`manager_narrative_prompt` 提示词 lm-v3、`manager_report_html` / Vue 渲染适配、测试与真库抽样（待人工补跑 2 份真库新叙事）。
- lm-v4（#4205，诊断落盘 #4204 之后）：紧凑合法路径索引 + `fact_ref` 保守纠偏 + 禁用词客观引用豁免，不放松 QC；`PROMPT_VERSION` 升 `lm-v4`，旧缓存自然失效。
- lm-v5（#4208）：提示词显式定义 `block` 对象形态并禁止纯字符串；`parse_narrative` 对 `_Block` 槽位的 JSON 字符串做无损归一（纯字符串仍拒绝），不放松 QC；`PROMPT_VERSION` 升 `lm-v5`，旧缓存自然失效。
- P0 事实层维度（#4165）已并入选本契约的输入事实包。
- P2（#4167 页面交互）与 P3（#4168 快照档案）已先期并入 `dev`，本契约的 `verdict.overall` / 可选 `sections` 与之衔接。
