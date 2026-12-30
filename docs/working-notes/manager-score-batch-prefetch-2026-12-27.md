# 经理评分批量预取（华泰，系统 Key，月度滚动）· 设计（2026-12-27）

> 状态：**已实现**（2026-12-27，PR #4147；用户 2026-12-27 确认口径与 5 条拍板）。
> 目标：把华泰基金经理评分**渐进式落库**，此后前端直接读库（零上游调用），
> 并为「择时好 / 总分高 / 个人能力强」等多维分析提供本地数据底座。

## 2026-12-30 更新：每日上限已取消

用户 2026-12-30 当场确认：华泰柏瑞 ETF Skill（`htbr`）**现在没有每日调用次数限制**，
本文中「500 次/日配额」「每日 ≤300 次批量预取」「交互预留 100」的口径**全部作废**
（下文保留为历史设计记录，不再代表现行行为）：

- `usage_ledger.DAILY_LIMITS = {}`（无 provider 有已知日硬上限，结构保留）；
  `INTERACTIVE_RESERVE` 已删除；台账拆成「只记账不限额」——
  `METERED_PROVIDERS = frozenset({'htbr'})` 仍记 `provider_daily_usage`（纯观测），
  `remaining_budget(daily_cap=None)` 返回 `None`（= 无限额）。
- `manager_score_prefetch.BATCH_DAILY_CAP = None` ⇒ 一轮可把全部到期候选（4,452 位）铺满；
  显式传 `daily_cap=int` 时旧行为不变。
- **保留**：`etf_connectors/base.py` 的 3 秒调用间隔（上游节奏要求）；冷却状态机 /
  30 天刷新 / 候选排序逻辑一概不变。

---

## 1. 规模与配额（实测，2026-12-27 `invest.db`）

| 项 | 实测 |
|---|---|
| 经理池 | `managers` **4,452** 位（`fund_managers` 35,124 条，全部有关联基金） |
| 已落库评分 | `manager_score` 93 条（htbr 46 / ttfund 47），覆盖率 ~1% |
| 已缓存华泰解析 | `external_id_mapping`（htbr/manager）50 条 |
| 华泰单条 payload | 均值 ~964 B、最大 1,000 B（7 维度 × percent/rank/peer_count） |
| 全量快照体积 | ~4.5 MB；`manager_score_history` 变化才追加，月度一轮约 53 MB/年 |

**调用次数账**（华泰：调用间隔 ≥3 秒 — `base.py:46`；每日配额已于 2026-12-30 确认取消）：

- 首轮铺全量：每人 `resolve`（姓名→personalCode）+ `image`（评分）≈ 2 次 ⇒ 4,452 × 2 ≈ **8,904 次**。
  - 按日限额 300 次 ⇒ **约 30 天**；400 次/天 ⇒ 约 22 天。
- 后续每轮刷新：`personal_code` 已随快照落库（`payload_json`）或记在抓取状态里 ⇒ 每人 **1 次** = 4,452 次。
  - 300 次/天 ⇒ **约 15 天**一轮；30 天月度滚动绰绰有余（占 ~50%），季度则更宽裕。
- 单日耗时：300 次 × 3 秒节流 ≈ 15 分钟纯等待 + 响应 ⇒ **约 20~40 分钟**（独立 job，不进 HTTP 请求）。

## 2. 拍板口径（2026-12-27）

1. **整把 Key 每日 500 次共享**（其它华泰 job：`etf_pcf_daily` / `etf_index_valuation` /
   `index_earning_forecast` 等也在烧同把 Key）⇒ 需要**统一配额台账**，批量只花
   `min(批量日上限 300, 500 − 今日已用 − 交互预留 100)`。
2. **系统 Key**（`user_id=None` 走 `HTBR_ETF_API_KEY`，`etf_connectors/service.py:5-8`）。
   由此推导：**读取门控放宽**——库里有快照即可展示（不再要求每个用户连接自己的华泰 Key）；
   仅用户主动 `refresh` 才回落到「已连接 → 用用户凭据；未连接 → 不发请求」。
3. **先华泰**（`provider='htbr'`）；天天基金画像本轮不进批量。
4. **优先级**：有在管规模（`managers.sum_scale` 大）优先，NULL/离任者排最后。
5. **本机跑、月度滚动**：每天 02:10 触发（休市日照跑），每人刷新间隔 ≥30 天；
   用状态表自然实现「第一天跑过的第二天不跑」「满 30 天后重新到期」。

## 3. 新增表（market 域，登记 `DATA_DOMAIN_REGISTRY`）

### 3.1 `manager_score_fetch_state`（抓取状态 / 游标）

每 `(mgr_code, provider)` 一行。与 `manager_score`（只有成功快照）分开：失败/空结果没有快照行，
仍必须记录尝试时间、失败类型与冷却，否则每轮反复烧配额。

| 列 | 用途 |
|---|---|
| `mgr_code` / `provider` | 唯一键（`uq_manager_score_fetch_state_mgr_provider`） |
| `last_attempt_at` / `last_success_at` | 选人排序与到期判定（`last_success_at` ≥30 天前才再次到期） |
| `last_status` | `ok` / `empty` / `ambiguous` / `error` |
| `last_message` | 截断 120 字的失败说明（排查用，不展示给用户） |
| `fail_count` | 连续失败次数（观测用） |
| `next_retry_at` | 冷却截止；过期即重新到期 |
| `company_sig` | 上次尝试时的公司名；**公司变了立即解除冷却**（经理换公司后可重试） |
| `last_personal_code` | 已解析的华泰内码；空结果后重试直接按 id 取，省一次 resolve |

### 3.2 `provider_daily_usage`（系统 Key 每日调用台账）

`(provider, usage_date)` 唯一；`count` 为当日已调用次数；`usage_date` 用东八区自然日
（`today_shanghai()`）。只记**系统 Key**（`invoke_etf(user_id=None)`）的调用；
用户自己的 Key 调用不占系统 Key 的 500 次额度。UPSERT 走 `ON CONFLICT ... DO UPDATE`
（SQLite 3.24+ / PG 通用），避免并发读改写丢计数。

## 4. 配额台账接入点

**唯一收口**：`etf_connectors/service.py::invoke_etf` —— 已解析 token 之后、
调用 connector 之前（失败也记账，因为尝试已发生；账本自身失败只告警不阻断，避免记账故障拖垮上游调用）。
仅当 `user_id is None` 且 `provider` 在 `usage_ledger.METERED_PROVIDERS`（当前 `{'htbr'}`，
2026-12-30 起只记账不限额）时 +1。

- 预取 job 每轮开始与每个候选前，从台账读 `calls_today`，算剩余预算；
  读台账失败直接停手（**拿不到配额数据不得继续烧**）。
- 其它华泰 job、手工 CLI 调用（`user_id=None`）自动计入同一本账，无需各处改。

## 5. 批量预取逻辑（新模块 `services/manager/manager_score_prefetch.py`）

Job 壳：`services/sync/jobs/manager_score_prefetch_job.py`（`SyncJob`，覆写 `run()`，注册进
`orchestrator._register_etf_jobs`，`target_kind=None` 自取目标）。

### 5.1 候选筛选与排序

1. 读全部 `managers`（`mgr_code`、`name`、`company_id`、`sum_scale`）与 `fund_companies.name`；
2. 读 `provider='htbr'` 的状态表；
3. 判定到期：
   - 从没尝试过（无状态行）→ 到期（组 0）；
   - `next_retry_at > now`（冷却中）→ 跳过；**除非** `last_status != 'ok'` 且
     `company_sig != 当前公司名`（换公司）→ 到期（组 1）；
   - 冷却已过 / `last_success_at` 为空或距今 ≥ 30 天 → 到期（组 1）；
   - 其余（30 天内成功）→ 跳过（「第一天跑过的第二天不跑」）。
4. 排序键：`(组 0/1, 规模缺失标志, -sum_scale, last_success_at)` —— 从未抓优先、规模大优先、
   缺失规模/离任者排最后。

### 5.2 状态机与冷却

| 结果 | `last_status` | 冷却（`next_retry_at`） | 说明 |
|---|---|---|---|
| 成功落库 | `ok` | 清空 | `fail_count=0`、`last_success_at=now` |
| 华泰无评分（`empty`） | `empty` | **7 天** | 已离任/暂无记录；不长期冷却 |
| resolve 重名/未收录 | `ambiguous` | **7 天**（换公司立即解除） | `next_retry_at = now + 7d`；`company_sig` 记当前公司 |
| 网络/5xx/鉴权等 | `error` | **1 天**（次日重试） | 临时失败不长期封杀 |

候选处理步骤：
1. 取已知 `personal_code`（状态行 `last_personal_code`，或 `manager_score.payload_json.personal_code`）；
2. 无已知内码 → `external_id.resolve_manager(db, name, company, user_id=None)`（缓存优先；
   唯一命中才返回 `personalCode`，否则 `ambiguous`）；
3. `sources.fetch_htbr(None, personal_code=code)` → `_persist(db, mgr_code, 'htbr', payload)`；
4. 写回状态行并 `commit()`（每候选一提交：既保进度，也让下一次读数拿到台账最新值）。

预算控制：循环前/每候选前读 `calls_today`：
`剩余 = min(300, 500 − calls_today − 100)`；若 `剩余 <= 0` 或不足本次所需（已知内码 1 次、
未知 2 次）则停止本轮（未处理完的下次继续）。结果 stats 记录
`budget / attempted / ok / empty / ambiguous / error / skipped`。

### 5.3 历史口径（`manager_score._persist` 收紧）

- 当前快照 `manager_score` 规则不变：`(mgr_code, provider)` 一行，不删旧行；
- 历史 `manager_score_history`：**`as_of` 或 `payload` 任一变化**使当前快照变化时记录；
  **同一 `(mgr_code, provider, as_of)` 只留一条**——同 `as_of` 且 payload 不同则更新该行
  （修正而不是新增时间点），同 `as_of` 且 payload 相同则幂等跳过；
- `fetched_at` 每次成功抓取都更新到当前快照行（反映最近一次刷新时刻）。

### 5.4 读取门控（`manager_score._source_view`）

- 有快照且 `refresh=false` → **直接返回 ok（读库），不要求已连接**（系统 Key 落库的公开数据）；
- 无快照且未连接 → `not_connected`（原行为，零上游调用）；
- `refresh=true` 且未连接但有快照 → 返回快照 + 「连接后可刷新（展示上次结果）」，不发请求；
- `refresh=true` 且已连接 → 走原同步刷新路径（用用户自己的凭据）。

## 6. 调度与配置

- `daily_scheduler._JOB_TEMPLATES` 新增 `manager_score_prefetch`：
  - 开关 `SCHEDULER_MANAGER_SCORE_PREFETCH_ENABLED`（默认 true，可关）；
  - cron `SCHEDULER_MANAGER_SCORE_PREFETCH_CRON`，默认 **`10 2 * * *`**（上海时区，凌晨错峰）；
  - `target_kind = None`（自取候选池，不吃持仓/自选池）；
  - 加入 `REST_DAY_JOB_NAMES`（休市日照跑；与交易日无关）。
- `backend/.env.example` 补两条开关（`guard_scheduler_env_example.py` 判据）。
- 手动：`pdm run sync --job manager_score_prefetch`（`DataSyncOrchestrator` 自动可达）。

## 7. 验收与判据

- `backend/tests/services/test_manager_score_prefetch.py`：
  - 配额台账：`record_system_call` 两次 → count=2；`batch_budget` 扣预留后正确；
    `calls_today=450` ⇒ 剩余 0（500−450−100<0）不烧；
  - 候选：首次全量/30 天内跳过/到期重跑/规模排序（大优先、NULL 最后）；
  - 成功落库：写 `manager_score` + history + 状态 `ok`；
  - 空结果（已离任 0 条）：`empty` + 7 天冷却 + `last_personal_code` 留存；冷却内跳过；到期重试；
  - 换公司：冷却内但 `company_sig` 变化 ⇒ 立刻重试；
  - 解析重名/未收录：`ambiguous` + 7 天冷却；
  - 上游异常：`error` + 1 天冷却；
  - 历史幂等：同 as_of 重跑不增行；同 as_of 改 payload 更新该行；新 as_of 追加一行；
  - 日限额：`daily_cap=2` 只跑 1 个候选（2 次调用）；剩 1 次预算不发起「resolve+image」半个候选。
- `test_manager_score.py`：新增「未连接但库里有快照 → 仍返回 ok」；「未连接+refresh → 展示上次结果」；
  原 `not_connected`/匿名无快照用例保持绿。
- 守卫：`guard_service_size.py`（新文件 ≤800/120/20；`daily_scheduler.py` / `sync/orchestrator.py`
  存量基线按 `--report` 实测回写并留理由）、`guard_scheduler_env_example.py`、
  `guard_job_schedule_coverage.py`、`guard_migrations_pg_aware.py`（无新迁移则不受影响）。
- 冒烟：用主仓解释器跑 `pytest tests/services/test_manager_score.py tests/services/test_manager_score_prefetch.py tests/services/test_local_daily_scheduler.py -p no:xdist -q`。

## 8. 非目标 / 边界

- 不做天天基金画像批量（ttfund 走用户扫码登录态与用户配额）；
- 不改前端（现有 `ManagerScore.vue` 读 `/api/products/manager-score/` 即可，落库后秒回）；
- 不做维度列化 / 排行页面（后续分析再议；本轮先把 7 维 JSON + 历史存齐）；
- 不新增人工点击触发批量（手动入口仅 CLI `sync --job`）。

## 9. 风险与回滚

- 风险：`daily_scheduler.py` 与 `sync/orchestrator.py` 在 `guard_service_size` 存量基线内
  （只减不增）→ 按历史先例以 `--report` 实测回写并写理由（仅接线：模板条目 + 注册一行）。
- 风险：配额记账 hook 在 `invoke_etf` → 仅对 `user_id=None` + `htbr` 生效；账本异常只告警，
  不影响既有 job/交互调用；性能为每调用一次主键 UPSERT。
- 回滚：删除 job 注册与模板条目即可停用批量；新表可保留（不影响读路径）；
  读取门控改动为独立小改，可单独 revert。
