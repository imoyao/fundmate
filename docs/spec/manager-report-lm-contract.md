---
title: 经理研究报告 LM 判断层输出契约（manager-report-lm-contract）
---

# 经理研究报告 LM 判断层输出契约（#4066 后续）

> 状态：**契约 v1**（2026-12-27）。与 `manager-report-series.md`（图表序列）、`manager-deep-analysis-caliber.md`（事实层口径）并列。
> 本文件只定义 **LM 判断层输出什么、如何机器质检、如何按权限渲染**；真实模型调用 / 异步任务 / 缓存表接线属下一阶段，不在本次范围（见 §8）。

## 1. 边界：三层各管什么

| 层 | 现有载体 | 本契约约束 |
|---|---|---|
| **事实层** | `GET /api/products/manager-deep-analysis/` → fact bundle（`manager_deep_analysis._assemble`，确定性、按 fingerprint 缓存、首次分析扣额） | **唯一数字真相源**；LM 不得新增、改写或推导新数字 |
| **LM 判断层** | 本契约（结构化 JSON） | 不产数字、不产 HTML、不产最终排版；每个判断必须挂 `fact_refs` |
| **渲染层** | 报告页（Vue）/ 未来单文件 HTML | 按 `audience` 决定是否渲染 `representative_products`；QC 不过则**不渲染 LM 层**、降级回事实层 |

- 确定性结论层（`manager_conclusion` 的三档「值得跟踪 / 观察 / 暂不跟踪」、`manager_review_conditions`、`manager_say_do`）**不由 LM 替代**：LM 只在事实层之上补充大白话解释、分层定位、可证伪条件、倾向性产品推荐理由、重点标记、章节配图。LM 不得与 `conclusion.tier` 矛盾（见 §4 QC2）。
- LM 不写 `research_material` / `research_snapshot`（研究档案由 #4069 独立承载），不新增任何上游 MCP 调用，不参与外部文章核验。

## 2. 输入与缓存键

- **输入**：`fact_bundle`（`manager-deep-analysis` 的 `data`：`mgr_code / name / window / subject / attribution / quadrants / drawdown / legs / holdings / scale / conclusion / review_conditions / ...`）+ `legs` + `prompt_version` + `fact_fingerprint`。
  - `fact_fingerprint` 由事实层缓存键给出（目前落 `manager_analysis_cache.fingerprint`，响应未外露）；生成入口须把本次命中的 fingerprint 作为输入与输出顶层字段回显，供质检比对。
- **缓存键**：`(mgr_code, legs, fact_fingerprint, prompt_version)`。
  - `prompt_version` 常量 `lm-v2`（`manager_narrative.PROMPT_VERSION`；`lm-v1` 为 #4148 初版）。改 system prompt、字段、质检规则任一须 bump；旧缓存自然失效。
  - `prompt_version` **不并入** `manager-deep-analysis` 的 fact fingerprint：结论缓存是确定性事实（扣首次分析额度），判断层是叙事缓存；合并会让 prompt 调整把事实缓存打废并重复扣额。
  - **`audience` 不进生成、不进缓存键**：一次生成服务公开态与私人决策卡两档，渲染时按 §6 裁剪。
- **生成预算**：走 `services/ai_recognizer/llm.py` 的 `call_llm` + `llm_user_scope.user_llm_scope(allow_text=True)`（BYOK 优先、失败 fail-loud 不静默回落系统 Key）；限次与 token 预算沿用 `guards.assert_available` 与独立 feature 配额（不得挤占 OCR 配额）。

## 3. 输出 JSON（contract_version = `v1`）

只输出**一个 JSON 对象**：无 Markdown 围栏、无解释文字、禁止多余字段。字段如下：

| 字段 | 类型 | 必填 | 约束 |
|---|---|---|---|
| `contract_version` | string | 是 | 必须为 `v1` |
| `prompt_version` | string | 是 | 必须与调用方当前版本一致（当前 `lm-v1`） |
| `mgr_code` | string | 是 | 与 fact bundle 的 `mgr_code` 一致 |
| `legs` | string | 是 | 与 fact bundle 的 `legs.key` 一致 |
| `fact_fingerprint` | string | 是 | 非空；与调用方传入的 fingerprint 一致 |
| `summary` | block | 是 | 大白话总解释，不替代 `conclusion.summary` |
| `sections[]` | section_block | 否 | `id ∈ {verdict, return, drawdown, timing, source, review}`，同 id 至多一条 |
| `positioning[]` | positioning_item | 是 | 1~3 个方向（`MAX_DIRECTIONS = 3`）；`key` 为 snake_case 稳定标识，`label` 是展示名；每项带 `fit_for` / `not_fit_for` |
| `falsifiable_conditions[]` | falsifiable_condition | 是 | **至少 1 条**；每条要有 `condition`（什么触发）与 `invalidates`（哪个判断作废、怎么办） |
| `representative_products` | object | 否 | **仅私人决策卡可渲染**（§6）；对象须含 `by_direction[]` 与 `excluded[]`；`direction ∈ positioning[].key`，每方向最多 1 主推 + 1 备选，方向数 ≤ 3 |
| `highlights[]` | block | 否 | 重点标记，每条带 `fact_refs` |
| `chart_bindings[]` | chart_binding | 否 | `section ∈` 上述六节；`chart ∈ {nav, drawdown, rolling_excess, annual, quadrants}`；同 section 至多一条 |
| `caveats[]` | string[] | 否 | 数据边界/降级说明；受同样禁用词约束 |

**block**：`{text: string(非空), fact_refs: string[](至少 1)}`。
**positioning_item**：`{key, label, fit_for, not_fit_for, fact_refs[]}`。
**falsifiable_condition**：`{key, condition, invalidates, fact_refs[]}`。
**product_pick**：`{fund_code: 6 位数字, reason(非空), fact_refs[]}`；
**direction_picks**：`{direction, primary: product_pick, backup?: product_pick}`；
**excluded**：`{fund_code, reason, fact_refs[]}`。

`fact_refs` 是 **fact bundle 的点分路径**，数组下标写成点段（例：`attribution.alpha_annual`、`conclusion.rules.0.observed`、`review_conditions.downgrade.signals.0.criterion`）。解析不到即判 QC 不过。

### 3.1 示例（结构示意）

```json
{
  "contract_version": "v1",
  "prompt_version": "lm-v1",
  "mgr_code": "5cce9e0ed351",
  "legs": "default",
  "fact_fingerprint": "<sha256>",
  "summary": {
    "text": "任职以来年化 α 12.34%，统计显著（t = 2.56），但最大回撤 -21.5%。",
    "fact_refs": ["attribution.alpha_annual", "attribution.alpha_t", "drawdown.max_drawdown"]
  },
  "sections": [
    {"id": "verdict", "text": "确定性结论为「值得跟踪」，核心依据是 α 显著。", "fact_refs": ["conclusion.tier", "conclusion.rules.0.observed"]}
  ],
  "positioning": [
    {
      "key": "offense",
      "label": "进攻仓",
      "fit_for": "能承受较大回撤的长期资金",
      "not_fit_for": "需要稳健底仓体验的人",
      "fact_refs": ["drawdown.max_drawdown", "legs.label"]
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
  "representative_products": {
    "by_direction": [
      {
        "direction": "offense",
        "primary": {"fund_code": "005827", "reason": "该经理任职最久的在管产品", "fact_refs": ["subject.fund_code"]},
        "backup": {"fund_code": "008261", "reason": "同方向备选", "fact_refs": ["subject.fund_code"]}
      }
    ],
    "excluded": []
  },
  "highlights": [
    {"text": "最大回撤 -21.5%", "fact_refs": ["drawdown.max_drawdown"]}
  ],
  "chart_bindings": [
    {"section": "return", "chart": "nav", "note": "累计净值与基准"}
  ],
  "caveats": ["不构成投资建议"]
}
```

> 示例中的数字/代码仅示意格式；真实输出必须逐项命中 fact bundle（§4 QC1）。
> 方向标签体系与现有风格腿的映射仍待校准（设计稿 §8 未决 #1）：本契约不预先写死方向枚举，但每个方向必须带可解析的 `fact_refs`；未来校准后可收紧为枚举（contract_version bump）。

## 4. 质检三道（机器可判，`manager_narrative.validate_narrative`）

任一不过 ⇒ **整份丢弃**，不半渲染、不自动二次改写。

| 编号 | 判据 | 机器判定 |
|---|---|---|
| **QC1** | 数字必须命中 fact bundle；`fact_refs` 必须可解析 | ① 扫所有 LM 文本字段里的数字 token（含百分号、负号；跳过 `fund_code` 与元数据），必须与 fact bundle 中的数字（数值本身/字符串内数字/百分数换算）在**四舍五入精度内**一致；② 所有 `fact_refs` 按点分路径解析到 fact bundle 实际值 |
| **QC2** | 结论与分层定位 / 失效条件 / 推荐不自相矛盾 | ① `sections[].id` 合法且不重复；② `positioning[].key` 不重复且 1~3 个；③ `representative_products`：`direction` 必须在 `positioning[].key` 中、方向 ≤3、主推/备选/排除的 `fund_code` 互斥且不重复、`by_direction` 非空；④ **fact bundle 的 `conclusion.tier == 'skip'` 时不得给倾向性代表作**（「暂不跟踪」与推荐代表作矛盾）；⑤ `chart_bindings` 的 section/chart 在允许集合内且 section 不重复；⑥ **在线归属核对（#4157）**：主推/备选 `fund_code` 必须命中 `fact_bundle.manager_funds.active_codes`（F10 在管），排除项必须命中 `known_codes`（在管或曾管）；清单缺失/为空 ⇒ 拒收（fail-closed） |
| **QC3** | 必带「什么情况下这个判断错了」，且不得出现 §2.1 禁止措辞 | ① `falsifiable_conditions` 至少 1 条，`condition` 与 `invalidates` 非空；② 所有文本字段过禁用词正则（买多少 / 怎么买 / 操作指令式买哪个，具体词表见 `manager_narrative.BANNED_PATTERNS`） |

补充规则：
- schema 层用 pydantic `extra='forbid'`：模型多输出字段、缺字段、字段类型不对均直接判不过，**不静默丢弃未知字段**。
- `summary` / `sections` / `positioning` / `falsifiable_conditions` / `highlights` / `representative_products` 的每个条目、`excluded` 条目都必须有至少 1 条 `fact_refs`。
- 数值来源提示：事实层所有百分比字段以「百分点数字」存放（如 `alpha_annual = 12.34` 表示 12.34%），校验器同时兼容 `0.1234 ↔ 12.34%` 的写法。

## 5. 生成提示词边界（写作规范）

- system prompt 必须包含：三层分工、字段 schema、`fact_refs` 路径要求、禁写措辞、可证伪条件必须给、不得发明数字、不得输出 HTML/Markdown 排版、不得写「买多少 / 怎么买 / 买哪个」。
- 输入只喂 `fact_bundle`（及其 fingerprint）、`legs`、`prompt_version`，不喂用户私有数据、不喂研究档案（避免与事实层混淆）。
- 模型输出**先解析 JSON 再过 §4 质检**；解析失败或 QC 不过 → 调用方记录原因并降级（不渲染 LM 层），**不得把半截文本或违规文本塞进页面**。
- 不调外部检索/不联网核验；无数据项照实说「数据不足」，不编造。

## 6. 权限分层渲染

| 渲染态 | 可见字段 |
|---|---|
| 公开态（`audience='public'`） | `summary / sections / positioning / falsifiable_conditions / highlights / chart_bindings / caveats`；**`representative_products` 置为 `null`**（不含倾向性具体产品推荐） |
| 私人决策卡（`audience='private'`） | 全部字段，含 `representative_products`（按定位匹配的代表作 + 排除说明） |

- 两档都**不写** §2.1 三类操作指令；渲染前统一调用 `manager_narrative.strip_for_audience(payload, audience)`，禁止由前端各页各自裁剪。
- `/manager/:mgrCode/report` 当前已要求 `manager-deep-analysis` 付费门禁；未来私人决策卡门槛必须落在**数据库层**（设计稿 §7），前端隐藏不算权限控制。
- 具体门槛由数据库层 `manager_decision_card_access` 与审核留痕 `manager_decision_card_audit` 决定（#4157，设计稿 §7.1），与付费等级解耦：无行 / `pending` / `rejected` / `revoked` / 过期一律 403；`manager_decision_card_access.require_private_access` 是三处 `private` 出口（叙事生成、异步任务入队与 worker、单文件 HTML）的唯一放行守卫；审核人由 `MANAGER_DECISION_CARD_REVIEWER_USER_IDS` env 白名单指定，未配置 fail-closed。
- 已登录且开通权益的用户默认按 `public` 渲染（观察态），`private` 仅向数据库层已授权用户开放。

## 7. 验收判据（本契约的测试）

- `backend/tests/services/test_manager_narrative.py` 覆盖：合法样本通过；未知 `fact_ref` 判不过；编造数字判不过；禁用措辞判不过；缺可证伪条件判不过；方向/产品数量与互斥判不过；`conclusion.tier='skip'` + 代表作判不过；`prompt_version`/fingerprint/mgr_code 不一致判不过；未知字段判不过；`parse_narrative` 容忍围栏但不让 QC 不过的输出通过；`strip_for_audience` 公开态剔除代表作、私人态保留、未知 audience 抛错。
- 现有 `docs/spec/index.md` 登记本文件；与 `manager-report-series.md` 的「不缓存/不扣额」口径一致（判断层是另一条缓存键，不污染事实缓存）。

## 8. 实施进度与不在本契约范围（下一阶段）

### 8.1 已落地（#4148，2026-12-27）

- `POST /api/products/manager-narrative/`：真实生成入口，提示词正文见 `services/manager/manager_narrative_prompt.py`，`prompt_version` 与 `manager_narrative.PROMPT_VERSION` 单一绑定；事实层 `manager-deep-analysis` 顶层回显 `fact_fingerprint`。
- 叙事缓存表 `manager_narrative_cache`：键 `(mgr_code, legs, fact_fingerprint, prompt_version)` 与事实层缓存彻底分离；只缓存 QC 通过的叙事，QC 不过返回 `status='degraded'`、报告页降级回事实层、不半渲染。
- 独立 feature `manager_narrative` 每日配额（不挤占 OCR / `research_summary`），走 `user_llm_scope(allow_text=True)`：BYOK 优先、失败 fail-loud 并退款。
- 报告页六节渲染 LM 解释段与「AI 解释 · 待核对」徽章；`strip_for_audience` 为唯一裁剪出口；私人决策卡数据库授权未落地前 `audience='private'` 403，不越权展示代表作。

### 8.2 仍属下一阶段

- ~~热集离线预生成 / 异步任务状态机与站内就绪通知（设计稿 §5–§6）；~~ **已落地（#4150）**：`manager_report_task` 状态机 `facts_ready → enriching → drafting → qcing → ready / failed`（部分唯一索引幂等、`started_at` CAS、TTL 自愈、跨请求轮询）、`POST/GET /api/products/manager-report-tasks/`、`MANAGER_REPORT_READY` 站内就绪契约（直达 `/manager/<mgrCode>/report`）、`manager_report_hotset` 动态表与周度离线预生成 job（系统 Key 预算受限、不扣用户配额、QC 不过不落缓存）；缓存命中时任务直接 `ready` 秒读；
- ~~单文件 HTML 渲染器与 `@media print` PDF 派生（归渲染层）；~~ **已落地（#4154）**：`GET /api/products/manager-report-html/` 与 `services/manager/manager_report_html.py` 确定性渲染零外链单文件（内联 pinned ECharts SVG renderer、品牌 CSS、事实/叙事 JSON 与口径脚注），公开态经 `strip_for_audience` 裁剪代表作、无叙事缓存时只渲染事实层；同一 HTML 经 `@media print` 四件套与 `__preparePrint()` 派生静态 PDF，报告页提供导出/打印入口；
- ~~私人决策卡数据库层授权字段与审核流程~~ **已落地（#4157，设计稿 §7.1）**：`manager_decision_card_access` + append-only `manager_decision_card_audit`、`GET|POST /api/products/manager-decision-card/access/`、`POST /api/products/manager-decision-card/review/`，env `MANAGER_DECISION_CARD_REVIEWER_USER_IDS` 审核人白名单 fail-closed；三处 `private` 出口（叙事生成、异步任务入队/worker、单文件 HTML）统一接 `require_private_access`；
- ~~候选代表作的事实在线核对~~ **已落地（#4157）**：`manager_deep_analysis` 下发 `manager_funds`（F10 在管 / 历史关联 / 代表作标记）并进 `fact_fingerprint`，QC2 收紧主推/备选命中 `active_codes`、排除项命中 `known_codes`，`prompt_version` 升至 `lm-v2`。

主线四步（#4148 / #4150 / #4154 / #4157）全部收口；后续仅剩上线措辞合规终审与定位标签体系校准（设计稿 §8 未决项）。
