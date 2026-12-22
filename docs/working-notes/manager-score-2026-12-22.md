# 基金经理评分与画像 · 接入说明（2026-12-22）

> 状态：**已接入**。经理详情页新增「经理评分」区块（华泰 7 维雷达图 + 天天基金画像），
> 数据走用户通道、持久化不过期；黑马经理候选池只读本地评分快照，基金池优选 13 榜不接评分。

---

## 1. 数据源口径

| 源 | provider | 通道 | 数据底座 | 形态 |
|---|---|---|---|---|
| 华泰经理评分 | `htbr` | 华泰柏瑞 ETF Skill 网关（用户 API Key） | 恒生聚源（`personalCode` 为聚源内码） | 7 条并列百分位记录 |
| 天天基金画像 | `ttfund` | 天天基金 Skill 网关（用户扫码登录态） | 天天基金 | 经理档案 + 业绩概览 + 风险指标 |

- **华泰柏瑞 ≠ 恒生聚源**：前者是接入通道（`channel`），后者是底层数据商（`vendor`），
  二者在 payload 中分开存字段，不混写。
- 华泰 7 条记录：综合评价、盈利能力、业绩稳定性、选股、择时、风险控制能力、个人能力。
  `percent = (1 - top / num) * 100`（实测验证）。
- **「综合评分」是接口返回的独立记录，不是前端加权总分**。它**不进雷达**（结论层 ≠ 第 7 个能力
  方向，且同类池与其他维度不同）；2026-12-22 二次修订后它**也不再单独成卡**：`percent`
  就是 `(1 − top/num) × 100`，与「超越同类」是同一个数，两张卡显示同一个值（96.3% / 96.33%）
  还容易被读成「96.3 分」。顶部 KPI 只留「同类排名」「超越同类」两格。
- label 用完整中文名（盈利能力 / 业绩稳定性 / 选股能力 / 择时能力 / 风险控制 / 个人能力），
  不压成两个字。
- 布局：单列流（评分在上、画像在下各占满宽）。宽容器下各自内部再分栏——雷达 + 子弹图并排、
  业绩概览 + 风险表并排；判据是 `@container mgr-score`（容器宽度），不是视口宽度。
- 天天基金 `risk_metrics` 实测嵌套在 `performance_overview.risk_metrics` 下（顶层为 null），
  归一化兼容两种形态；`performance_overview.max_drawdown`（实测 0.6234，与 `risk_metrics` 的
  百分数量纲不一致）**刻意不取**，只展示 `risk_metrics` 的 1/3/5 年窗口。
- ⚠️ `risk_metrics.max_drawdown` 的 1/3/5 年可能**同值**（董辰三个窗口都是 14.78%），
  这不是脏数据、**不要去重**：窗口是嵌套的，最坏回撤落在近一年内时三个窗口必然取到同一个
  极值。本地 10 位经理快照实测 4 位同值，其中两位连「近半年」都同值（最坏回撤发生在半年内）；
  而 `half_year` 与 `year_5` 不同值的样本同时存在（21b4b0f8df8e：22.98% / 27.39%）
  ⇒ 上游确实按窗口计算，同值只是「最坏事件落在最窄窗口内」。用去重把三格并成一格，会连
  「三个窗口都没更新」也一起盖掉——那种时候显示三次同值反而是唯一的信号。

## 2. 用户通道门控

- 通过 `connected_providers(user_id)` 判断用户是否连接对应源：
  - `htbr` → 华泰柏瑞 ETF 用户 API Key；
  - `ttfund` → 天天基金扫码登录态。
- 未连接：返回 `status='not_connected'`，**不发上游请求**，不回退平台额度、不串用他人凭据；
  前端展示「去连接」引导或整块降级。
- 未登录等同未连接。

## 3. 持久化

新建两张表（market 域，见 `app/core/db_factory.py`）：

- `manager_score`：当前快照，`unique(mgr_code, provider)`，不设 TTL、不删旧数据。
- `manager_score_history`：成功获取且 payload 内容变化时追加；内容未变只更新 `fetched_at`。

读取策略：缓存优先，命中直接返回不烧额度；`refresh=true` 才重拉。拉取失败保留旧快照并提示
「展示上次结果」；无旧快照返回 `empty` / `auth_required` / `error`。

## 4. API

`GET /api/products/manager-score/?mgr_code=<code>&refresh=<bool>`

- 返回 `{mgr_code, name, sources[]}`，每个 source 含：
  `provider / label / connected / connect_card / status / message / payload / as_of / fetched_at`。
- 出参去掉内部编号 `personal_code`（仅供刷新复用，不向用户展示）。
- 经理不存在 404，缺参 422。

## 5. 前端

- `ProductManagerSection.vue` → `<ManagerScore :mgr-code>`，位于 `ManagerIdentity` 之后。
- `ManagerScore.vue`（容器：取数 / Tab / 连接引导 / 刷新）
  - `ManagerScoreRadar.vue`（华泰 7 轴雷达图 + 维度明细 + 同类池脚注）
  - `ManagerScoreTtfund.vue`（天天基金档案 / 业绩概览 / 风险指标表）
- ECharts 按需注册新增 `RadarChart` + `RadarComponent`（漏注册会静默不画）。

## 6. 排行榜接入判断

| 榜单 | 默认 cron | 刷新频率 | 结论 |
|---|---|---|---|
| `fund_leaderboard`（基金池优选 13 榜） | `50 21 * * *` | 每日 | **不接**评分 |
| `blackhorse_candidate`（黑马经理候选池） | `50 2 2 1,4,7,10 *` | 季度 | **接入**本地评分快照 |

黑马候选接入方式：`_score_badges()` 只读 `manager_score` 中 `provider='htbr'` 的当前快照，
取 `overall.percent` 作为 `overall_percent`；零外部请求；无评分返回 `null`，前端显示「—」，不造 0。

## 7. 判据

- 后端：`tests/services/test_manager_score.py`（15）、
  `tests/domains/products/test_manager_score_endpoint.py`（4）、
  `tests/services/test_blackhorse_candidates.py`（16）。
- 前端：`mgrModel.spec.ts`（31）、`useBlackhorseCandidates.spec.ts`（11）、
  `echartsRegistry.spec.ts`（4）。
- 守卫：`scripts/guard_service_size.py`（db_factory 1120→1123，已按规则回写基线）。
