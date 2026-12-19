# 策略诊断：状态跃迁预警 + 策略筛选 + 人话文案（增量架构设计）

- 日期：2026-12-01
- worktree：`D:/codes/fundmate-strategy-alert`，分支 `feat/strategy-alert-notify`，基线 `dev@545a50aad`
- 上游：`docs/working-notes/strategy-diagnosis-alert-prd-2026-12-01.md`（已定稿）
- 范围：**只做增量**，不重述已上线的 `#2224` / `#2225` / `#2237` 功能

---

## 0. 四个「PRD 未定、架构定死」的结论

| # | 问题 | 结论 | 一句话理由 |
|---|---|---|---|
| 1 | 每日触发走哪条通道 | **(a) 进 `daily_scheduler._JOB_TEMPLATES`**，cron `45 22 * * *`，job 名 `strategy_signal` | 「数据日变化 + 用户直接可见」双满足；四段契约有真实语义；先例 `periodic_review` / `asset_snapshot` 同为纯本地 job；单一注册点同时覆盖 APScheduler 与一次性进程两条入口 |
| 2 | 多家庭遍历 | `families` 表 **keyset 分页**（`id > last_id`，页长 200，硬上限 2000），**逐家庭独立事务**，单家庭失败只 `rollback` 自己 | 无请求上下文，必须自己枚举；一个家庭的写入失败绝不能回滚别家 |
| 3 | 事务边界 | 请求路径由 `teardown_request_session` 统一 commit；调度路径由 job **逐家庭** commit；`emit_many` 保持只 `flush`；写入顺序 **先通知、后快照** | 一个请求一个事务已经成立，不许在服务里 `commit()`；先通知后快照 ⇒ 任一步失败整体回滚，下次重算仍能重新产生跃迁（事件不会永久丢失） |
| 4 | 筛选与请求竞态 | 序号与 `loading` 都放 **composable `useStrategyDiagnosis` 闭包**；默认全选 = **不传 `strategy`** | 组件只受控展示、不发请求；不传 = 后端「当前可运行全部」，首屏**一次**请求即可，传全部 code 需先等 `strategies` 回来 ⇒ 两次请求 |

---

## 1. 变更概览

**一句话**：给策略引擎加一条「状态记忆」——每天 22:45 用当日已落库的净值重算全持仓诊断，只在某标的从非预警区间**跨进** `reduce`/`sell` 的那一天写一条 P1 站内消息，同时把诊断页的策略/状态筛选与全部指标文案改成人话。

涉及层：

| 层 | 变更 |
|---|---|
| 数据模型 | 新表 `strategy_signal_states`（user 域） |
| 分类枚举 | `NotificationSourceType.STRATEGY_SIGNAL='strategy_signal'`，挂在 `NotificationCategory.STRATEGY` 下 |
| 服务层（新增） | `strategy_engine/signal_state.py`（快照仓储 + 跃迁判定纯函数）、`strategy_engine/signal_alerts.py`（通知生产） |
| 调度 | 新 job `sync/jobs/strategy_signal_job.py`；接入 `_JOB_TEMPLATES` / `REST_DAY_JOB_NAMES` / `build_execution_plan` |
| 接口 | `POST /reminders/refresh/` 响应扩为三键；`GET /diagnosis/` 增可选 `state_since` |
| 前端 | `api/strategyEngine.ts` 类型与参数；`useStrategyConfig.ts` 加筛选态 + 请求序号；新增 `StrategyFilterBar.vue` / `MetricLabel.vue` / `BehaviorOverviewBar.vue`；`diagnosisModel.ts` 文案表 |
| 文案 | 19 行对照表全部落 `diagnosisModel.ts` 常量；预警消息模板落 `signal_alerts.py` |

**不改的**：`notification_service.py`（160 行，只复用）、`allocation_reminders.py`（151 行，保持原样返回配比条数）、`diagnosis.py`（299 行 / max_cc 20，零余量）、`data_provider.py`（360 行）、`behavior_profile.py`（453 行）、`migrations*.py`（不在本 PR 增加任何函数，理由见 §2.5）。

---

## 2. 实现方案与准入论证

### 2.1 调度通道：为什么是 (a) 进 `_JOB_TEMPLATES`

三条候选通道的准入条件都写在代码里，逐条对照：

| 通道 | 准入判据（代码原文） | 本功能是否成立 |
|---|---|---|
| `local_checks`（巡检，#3078） | 零外部请求 / **只读业务表**（唯一写是 `sync_logs`）/ 判定口径已存在 | **不成立**：要写 `notifications` + `strategy_signal_states` 两张业务表 |
| `daily_scheduler._JOB_TEMPLATES` | 每项必须是编排器 `SyncJob`（四段契约）；判据「数据日变化 + 用户直接可见」 | **成立**，见下 |
| 请求内显式触发 | 已有，只扫配比偏离 | 成立但不是「每日自动」 |

选 (a) 的四条论证：

1. **判据一：数据日变化。** 净值 21:30 落库，22:45 时 `signal.as_of` 通常已比昨日推进一格；`last_as_of` 相同则整轮跳过（见本节末「幂等判据」），因此「日变」不是形式上的成立，而是**有判据拦着空跑**。
2. **判据二：用户直接可见。** 产物是铃铛红点 + 消息盒里的 P1 消息，属最直接的可见物。
3. **四段契约不是空实现**（这一条正对 `local_checks` 模块头批评的「四段空实现的假 job」）：
   - `_fetch_data`：读**当日已落库**的净值序列 + 持仓（零外部请求，`DataProvider` 现成）；
   - `_validate_data`：`signal.as_of` 与快照 `last_as_of` 比对，同则剔除（真实判据）；
   - `_deduplicate`：按 `build_dedup_key(SOURCE_TYPE, f'{symbol}:{code}', run_day)` 归并（真实语义，一个标的两个策略是两条）；
   - `_save_data`：写 `notifications` + upsert `strategy_signal_states`，同一事务。
4. **有同构先例，不是新范式。** `periodic_review`（纯本地计算、产物用户可见、就绪判定在 job 内、遍历家庭、逐家庭 commit/rollback）、`asset_snapshot`、`position_price`、`nav_backfill`、`orphan_backfill` 全部在 `_JOB_TEMPLATES` 里且都不联网 ⇒「零外部请求 + 只读业务表」是**巡检通道**的准入，不是**日跑通道**的准入。

为什么**不**新开一条 post-sync hook 通道（PRD 给的 b 方案）：`_JOB_TEMPLATES` 的 job 天然被两条入口覆盖（APScheduler 走 `_register_jobs`、一次性进程走 `build_execution_plan`），而 `local_checks` 当初为了「两条都能到」不得不维护 `register_checks` + `run_due_checks` 两个入口（见其模块头 §两条入口）。新通道要复刻这套双入口 + 文档 + 测试，换来的语义纯度提升不足以抵成本。

为什么不选 (c) 「读通知列表时懒生成」：三条硬伤——
- **时点消失**：PRD P0-6 固定 22:45；懒生成只能「用户来了才判」，用户不打开就永远没有那条消息，与「发生的那一刻成为提醒」直接冲突。
- **拖慢消息盒**：`lay-notice` 的 `onVisibleChange` **每次展开都重拉** `GET /api/notifications/`（注释写明「缓存住就会让新消息永不出现」）。跃迁判定要读全持仓净值序列（每标的至少一次 `daily_worth` 区间查询 + 60 行以上），把 O(持仓数 × 序列长) 的读挂在这条高频轻端点上，是把铃铛变成诊断页。
- **幂等只挡写不挡算**：`as_of` 判据能保证「不重复写」，但每次打开消息盒仍要把整套诊断重算一遍才发现「没有变化」。

**触发时点**：`45 22 * * *`（Asia/Shanghai，`SCHEDULER_SIGNAL_ALERT_CRON` 可覆盖）。晚于净值 21:30 / 现价 22:15 / 回填 22:35，早于资产快照 23:45——资产快照锁「当日最终账面值」，跃迁扫描只读净值，插在它前面不会污染账面口径。

**幂等判据**（两层，缺一不可）：
- 第一层（省算）：`strategy_signal_states.last_as_of >= signal.as_of` ⇒ 跳过该 `(symbol, strategy_code)`，不判定、不写通知、不写快照。用 `>=` 而非 `==`：净值回填理论上不会让序列回退，但一个等号抵不住「数据源回退一格」时重复判定。
- 第二层（防重）：`dedup_key = strategy_signal:{symbol}:{strategy_code}:{run_day}`，由 `uq_notification_family_dedup` 唯一约束兜底。`run_day = today_shanghai()`，与 `as_of` 不同源是刻意的（PRD 附录 A 末段）。

**失败对其它 job 的影响**：零。
- `run_sync_job` 用 `except Exception` 兜住一切并返回 `{'status':'error'}`，调度线程不会因它断开；
- APScheduler `max_instances=1` + `coalesce=True`：不会并发堆积、错过只补一次；
- job 内部逐家庭 `try/except/rollback`，**绝不外抛**（同 `PeriodicReviewJob.run`）；
- 候选池过滤：只扫 `provider.holdings(fid)` 非空的家庭，空家庭直接 `skipped`。

**在哪一行注册**（四处，缺一处就有「看起来在跑其实没跑」）：

| 文件 | 位置 | 内容 |
|---|---|---|
| `backend/app/services/sync/orchestrator.py` | `_register_jobs()` 末尾 | `self.jobs['strategy_signal'] = StrategySignalJob(self.db)` |
| `backend/app/services/daily_scheduler.py` | `_JOB_TEMPLATES` 末尾（`asset_snapshot` 之后） | `('strategy_signal', ENV_SIGNAL_ALERT_ENABLED, ENV_SIGNAL_ALERT_CRON, DEFAULT_SIGNAL_ALERT_CRON, None, '策略状态跃迁预警（纯本地，读当日净值写站内提醒）')` |
| `backend/app/services/daily_scheduler.py` | `REST_DAY_JOB_NAMES` | 加 `'strategy_signal'`：休市日 `fund_nav` 会补上一交易日净值（`fund_valuation_reconcile` 的注释即此场景），若本 job 休市日不跑，周五的跃迁要等到周一才判；`as_of` 幂等保证补跑不产生重复消息 |
| `backend/app/services/sync/orchestrator.py` | `build_execution_plan()` 第一梯队，`('asset_snapshot', [])` **之前** | `('strategy_signal', [])`——一次性进程（CI `daily-snapshot.yml` 跑 `pdm run scheduler`）只认这张表，不加就等于部署侧永不执行（这正是 `guard_job_schedule_coverage.py` 存在的原因） |

> 注：`periodic_review` 目前只注册进 APScheduler、**不在** `build_execution_plan` 里，因此一次性进程路径上它不跑。本设计不复刻这个缺口：本 job 两条路径都登记，并在 T05 加一条断言（`test_strategy_signal_job_wiring.py`）钉住「四处登记齐全」。

### 2.2 多家庭遍历

- **遍历源 = `families` 表**（`Family.id`）。理由：`periodic_review` 走 `Ledger.family_id DISTINCT`，那是"有账本的家庭"；本功能的输入是**持仓**，而家庭是账本的归属容器（`families/models.py` 模块头）。用 `Family` 是权威全集，且不必与 `ledgers` / `positions` 的软删除口径纠缠。
- **分页**：keyset（`WHERE id > last_id ORDER BY id ASC LIMIT page_size`），`page_size=200`。不用 `offset`：家庭数增长时深分页会反复扫；keyset 天然幂等、可中断续跑。
- **限流**：零外部请求 ⇒ 不需要抓取礼仪（`apply_jitter` 只对外部源有意义）。但有两条硬闸：
  - `MAX_FAMILIES_PER_RUN`（env `SCHEDULER_SIGNAL_ALERT_MAX_FAMILIES`，默认 2000）：超限时停止并把 `truncated: True` 写进 `stats` + `logger.warning`，绝不静默截断；
  - 空家庭跳过：`provider.holdings(fid)` 为空 ⇒ 计入 `skipped`，不做任何诊断。
- **单家庭失败**：`try: ...; self.db.commit()` / `except Exception: self.db.rollback(); failed += 1; errors.append(f'family_id={fid}: {e}')`，**继续下一个家庭**。job 结束时 `status = SUCCESS if failed == 0 else FAILED`（与 `PeriodicReviewJob` 同口径），errors 进 `sync_logs.error_detail`。
- **每家庭独立事务**：非请求上下文的 `get_db()` 是「每次独立会话、只关不提交」（`core/database.py` 的 `_scoped_session`）。所以**必须逐家庭 commit**；否则第 3 个家庭失败时的 `rollback()` 会把第 1、2 个家庭的通知与快照一起丢掉——那是「静默漏报」，比报错贵得多。

### 2.3 事务边界与「快照已更新、通知没写」的防护

| 路径 | 事务由谁提交 | 说明 |
|---|---|---|
| `POST /api/strategy/engine/reminders/refresh/` | `teardown_request_session`（请求收尾统一 commit / 异常回滚） | 视图与两个服务都不 `commit()`，只 `flush()` |
| `strategy_signal` job | **job 自己**，逐家庭一次 `self.db.commit()` | 非请求上下文不提交即丢失（`database.py` 对该坑有实测记录） |

`notification_service.emit_many` 只 `flush()` 不 `commit()` —— **不改**。它的模块头把原因写死了：它常在请求路径被调用，`commit()` 会把同一事务里其它未提交改动一起提交/回滚。原子性因此不靠某个函数 `commit`，而靠：

> **同一 Session + 同一事务 + 顺序固定**：读快照 → 判跃迁 → `emit_many(flush)` → `upsert_state(flush)` →（请求：teardown commit / job：family commit）

**先写通知、后写快照**，这是刻意顺序：若第二步（或 commit）失败，整个事务回滚 ⇒ 快照仍是旧值 ⇒ 下一轮重算会**再次**产生同一次跃迁（dedup_key 含日期，同日仍只有一条）。反过来若先写快照，一旦有人日后在中间插了 `commit()`，「快照已前进、通知没写」就会让这次跃迁**永久消失**。

三道兜底，缺一不可：

1. **唯一约束** `uq_notification_family_dedup`：并发/重试下同键只留一条（`emit_many` 先查后插是"避免 rollback 连带"的优化，唯一约束才是正确性来源）。
2. **快照 upsert 不用 `ON CONFLICT`**：先按 `(family_id, symbol, strategy_code)` 批量 `IN` 查一次（同一次扫描只用一条 SQL），命中就改字段、未命中就 `db.add()`。双方言（SQLite / PG）一致，且不会因并发撞约束把整批回滚。
3. **`last_as_of` 只在事务内推进**：它是"这份净值已经判过"的唯一凭据，必须与通知同生共死。

### 2.4 筛选与请求的竞态

- **序号与 `loading` 都在 composable**（`useStrategyDiagnosis` 的闭包变量 `let requestSeq = 0`）。组件（`StrategyFilterBar.vue`）只 `emit`，不持有请求态——否则「loading 归属」会被拆成两处，必然出现「旧响应关掉了新请求的 loading」。
- **只采纳最后一次**：

  ```ts
  async function loadDiagnosis(codes?: string[]) {
    const mySeq = ++requestSeq;
    diagnosisLoading.value = true;
    try {
      const res = await getEngineDiagnosis(codes);
      if (mySeq !== requestSeq) return;        // 旧响应：整段丢弃，连 loading 都不碰
      diagnosis.value = res.data ?? null;
      diagnosisError.value = false;
    } catch (e) {
      if (mySeq === requestSeq) diagnosisError.value = true;
    } finally {
      if (mySeq === requestSeq) diagnosisLoading.value = false;
    }
  }
  ```

- **默认全选 = 不传 `strategy`**（选 B），三条理由：
  1. 后端 `request.args.getlist('strategy') or None` ⇒ 不传即「全部可运行策略」，与 `registry.satisfiable(DEFAULT_DATA_SUPPLY)` 同源；传全部 code 必须**先**等 `GET /strategies/` 回来才知道要传什么 ⇒ 首屏两次请求（串行），违反 PRD §6.2「只能有一次请求」。
  2. 「全选」是 UI 概念：`strategies` 到达后回填 `selectedStrategyCodes = 全部 code`（只为让选择器显示成已选中），**不触发请求**。
  3. 可选策略集合会随数据供给变化，硬编码"传全部"会把"当前可运行"冻在前端。
- **程序回填不得触发请求**：不用 `watch(selectedStrategyCodes, load)`，改成事件驱动——`el-select` 的 `@change` → `onStrategyChange(codes)` → 才请求。回填走 `syncSelection(codes)`（只赋值）。这条要写进单测（§7 任务 T04 验收点）。
- **用户清空勾选**（`codes.length === 0`）：**不发请求**，直接把 `diagnosis` 当空结果处理（`filteredItems=[]`，空态走「筛选后无匹配」）。理由：传空数组给后端会被 `or None` 翻成"全量"，语义正好相反——一次请求就会得到一个"看起来没筛"的结果。这是本设计里最容易写错的一处。

### 2.5 为什么本 PR 不写迁移

`create_all()` **会**为新表建表并连带建立 `__table_args__` 里的唯一键与索引；"不补索引、不建已有表的新列"说的是**已有表**。先例：`notifications`（#2236）、`target_allocations`（#2237 首建）、`periodic_review_reports`（#875）都是纯新表，**都没有为"建表"写迁移**；`migrations_strategy.py` 存在的唯一理由是「给已存在的 `target_allocations` 加 `portfolio_id` 并重建唯一键」。

本 PR 只新增一张表 ⇒ `create_all` 足够，`core/migrations.py`（3014 行）与 `core/migrations_strategy.py`（161 行）**一行不动**。这是体量守卫口径下的最优解：这两份文件的基线都不允许增长，而它们能解决的问题本 PR 一个都不存在。

必须做的两件替代动作：
1. `db_factory.DATA_DOMAIN_REGISTRY['strategy_signal_states'] = DOMAIN_USER`（`validate_domain_labels` 在 `init_db` 里对未登记表直接拒绝启动）；
2. 新模型写进 `app/domains/strategy/models.py`（同一文件已被 `daily_scheduler` 顶层 import，`app/domains/strategy/__init__.py` 与蓝图亦导入 ⇒ 建表时模型必已注册）。

### 2.6 体量守卫口径（本 PR 的「基线税」）

涉及文件与当前实测（`python scripts/guard_service_size.py` 全绿，实测=基线）：

| 文件 | 当前 | 本 PR 后（估） | 增量用途 |
|---|---|---|---|
| `app/services/daily_scheduler.py` | 1160 | ~1176 | `_JOB_TEMPLATES` 一项 + `REST_DAY_JOB_NAMES` 一行 + 两行常量/注释 |
| `app/services/sync/orchestrator.py` | 827 | ~835 | import + `self.jobs[...]` + 执行计划一行 + 注释 |
| `app/core/db_factory.py` | 1083 | 1084 | 域登记一行 |
| `app/core/notification_categories.py` | 72 | 74 | 枚举成员 + STRATEGY 集合 |
| `app/domains/strategy/engine/views.py` | 86 | ~100 | 视图厚度守卫上限 400，无基线，无需回写 |

**规则**：这四份基线文件用 `--report` 同 PR 回写，并在 `scripts/guard_service_size.py` 的历史注释块里追加一行说明（先例：`sync/orchestrator.py 821→827（+6：注册 periodic_review job）`）。增量全部是**接线**，没有一行业务逻辑——业务逻辑全在三个新文件里（`signal_state.py` / `signal_alerts.py` / `strategy_signal_job.py`，走 `NEW_FILE_LIMITS` 800/120/20）。

---

## 3. 数据模型

### 3.1 表 `strategy_signal_states`（user 域）

```python
class StrategySignalState(Base, PrimaryKeyMixin, TimestampMixin, FamilyScopedMixin):
    """策略状态快照：记住每只标的在每个策略下最后一次**可判定**的动作。"""

    __tablename__ = 'strategy_signal_states'

    symbol = Column(String(32), nullable=False, comment='标的代码（与 positions.symbol 同字面量）')
    strategy_code = Column(String(48), nullable=False, comment='策略 code（如 trend_following）')
    last_action = Column(String(16), nullable=False, comment='buy/hold/reduce/sell；watch 不入表')
    changed_on = Column(Date, nullable=False, comment='进入当前 action 的判定日（signal.as_of，缺失用运行日）')
    last_as_of = Column(Date, nullable=False, comment='最近一次判定所用净值日；相同则跳过本轮判定')

    __table_args__ = (
        UniqueConstraint('family_id', 'symbol', 'strategy_code', name='uq_strategy_signal_state'),
    )
```

要点：

- **`Date` 不是 `DateTime`**：三列都是"哪一天"，带时间会让 `last_as_of` 的等值比较引入时区噪声。
- **唯一键 `uq_strategy_signal_state` = 全表唯一索引**，其最左列即 `family_id` ⇒ 本表**不需要**额外的 `(family_id)` 普通索引（跃迁扫描是 `WHERE family_id=? AND (symbol, strategy_code) IN (...)`，走这条唯一索引）。
- **不加 CHECK 约束**：`last_action` 的取值域由服务层 `LAST_ACTIONS` 常量 + 单测保证。加 CHECK 会让 `create_all`（新库）与未来补约束（存量库）出现两套 DDL，而本表根本没有存量库。
- **域登记**：`DATA_DOMAIN_REGISTRY['strategy_signal_states'] = DOMAIN_USER`（含 `family_id`、用户私有；与 `target_allocations` / `notifications` 同域）。
- **不删行**：标的离开持仓时快照保留（PRD 5.3-7：清仓本身不是状态跃迁事件；也对应 §9.2 拍板的「重新建仓不再提醒」）。

### 3.2 三条读路径（数据策略准入，落到具体调用点）

| # | 读路径 | 调用点 | 说明 |
|---|---|---|---|
| 1 | **跃迁判定**（主读路径，本表存在的唯一理由） | `signal_state.load_states(db, family_id, keys)` ← `signal_alerts.refresh_signal_alerts()` | 每轮每家庭**一次** `IN` 批量读；不逐标的查 |
| 2 | **页面展示**「该状态自 X 日起」（P1-2） | `engine/views.py` → `signal_state.attach_state_since(db, family_id, data)` | 复用同一次批量读的形态，把 `changed_on` 注入每个 `signal` 的 `state_since` |
| 3 | **排障**：通知表有记录但快照没更新 | job `stats`（`states_written` / `skipped_same_asof` / `signal_created`）+ 手工 SQL | 三个计数在同一行 `sync_logs.stats` 里，「写了通知没推快照」与「推了快照没写通知」可直接分辨 |

### 3.3 需要同步更新的既有真相源

| 文件 | 变更 |
|---|---|
| `backend/app/core/notification_categories.py` | `NotificationSourceType.STRATEGY_SIGNAL = 'strategy_signal'`；`CATEGORY_SOURCE_TYPES[STRATEGY] = frozenset({ALLOCATION_DEVIATION, STRATEGY_SIGNAL})` |
| `backend/app/domains/notification/models.py` | `source_type` 列注释里的示例 `trend_signal` 改为 `strategy_signal`（PRD 定名，避免两套叫法） |
| `frontend/src/api/notification.ts` | 同上注释对齐（类型 `NotificationCategory` 已含 `strategy`，无需改类型） |

命名对齐：PRD 定为 `strategy_signal`，**沿用 PRD**；`notification/models.py` 里早写的 `trend_signal` 只是举例，本次把它改掉，不留两套叫法。

---

## 4. 类与接口设计

```mermaid
classDiagram
    direction LR

    class StrategySignalState {
        <<表 strategy_signal_states · user 域>>
        +int id
        +int family_id
        +str symbol
        +str strategy_code
        +str last_action
        +date changed_on
        +date last_as_of
        +UniqueConstraint(family_id, symbol, strategy_code)
    }

    class SignalStateRow {
        <<frozen dataclass>>
        +str symbol
        +str strategy_code
        +str last_action
        +date changed_on
        +date last_as_of
    }

    class TransitionDecision {
        <<frozen dataclass>>
        +bool should_notify
        +bool write_state
        +str resolved_action
        +date changed_on
        +Optional~str~ skip_reason
    }

    class signal_state {
        <<module signal_state.py · services/strategy_engine>>
        +LAST_ACTIONS tuple
        +ALERT_ACTIONS frozenset
        +load_states(db, family_id, keys) dict
        +decide_transition(prev, action, as_of, run_day) TransitionDecision
        +upsert_state(db, family_id, symbol, strategy_code, action, changed_on, as_of) str
        +attach_state_since(db, family_id, data) dict
    }

    class signal_alerts {
        <<module signal_alerts.py · services/strategy_engine>>
        +SOURCE_TYPE str
        +REMINDER_LEVEL str
        +ACTION_LABELS dict
        +build_signal_message(name, symbol, strategy_name, from_action, to_action, as_of) tuple
        +collect_transitions(decisions, run_day) list
        +refresh_signal_alerts(db, family_id, data, run_day) dict
        +strategy_names(provider_db) dict
    }

    class StrategySignalJob {
        <<SyncJob · sync/jobs/strategy_signal_job.py>>
        +__init__(db)
        +get_name() str
        +run(full_sync, targets) dict
        -_family_id_pages(page_size) Iterator
        -_scan_family(family_id, run_day) dict
    }

    class notification_service {
        <<既有 · 不改>>
        +build_dedup_key(source_type, source_key, day) str
        +emit_many(db, family_id, candidates) int
    }

    class DataProvider {
        <<既有 · 不改>>
        +holdings(family_id) list
        +nav_series(symbol, limit, start) tuple
    }

    class diagnose_holdings {
        <<既有 · 不改>>
        +diagnose_holdings(provider, family_id, strategy_codes, limit) dict
    }

    class engine_views {
        <<views · domains/strategy/engine>>
        +get_holdings_diagnosis() Response
        +refresh_reminders() Response
    }

    StrategySignalJob ..> signal_alerts : 每家庭调一次
    StrategySignalJob ..> StrategySignalState : upsert
    StrategySignalJob ..> DataProvider : 持仓 + 净值
    signal_alerts --> signal_state : 读快照 / 判跃迁 / 写快照
    signal_alerts ..> notification_service : emit_many(只 flush)
    signal_alerts ..> diagnose_holdings : 复用同一套诊断（不重写规则）
    engine_views ..> signal_alerts : POST refresh
    engine_views ..> signal_state : attach_state_since
    signal_state ..> StrategySignalState : ORM
    signal_state ..> TransitionDecision : 产出
```

补充说明（图里放不下的）：

- `signal_alerts.refresh_signal_alerts()` **复用 `diagnose_holdings()`**，不重写规则：`provider = DataProvider(db)`；`data = diagnose_holdings(provider, family_id)`（不传 `strategy_codes` ⇒ 全部可运行策略，与页面同源）。这是"通知与页面永不分叉"的唯一保证——若各写一套，界面上是 `reduce`、消息里是 `sell` 只是时间问题。
- `strategy_names` 取 `diagnosis.list_strategies()` 的 `{code: name}`，不硬编码「趋势跟踪」。
- **`decide_transition` 是纯函数**（不碰 DB、不碰 flask），PRD 5.3 的 8 条不通知场景全部在它里面用单测钉死，判定顺序如下：

  | 序 | 条件 | should_notify | write_state | 命中 PRD |
  |---|---|---|---|---|
  | 1 | `action == 'watch'` | False | **False**（不覆盖快照） | 5.3-5 |
  | 2 | `prev is None`（含 as_of 缺失） | False | True（落基线，`changed_on=as_of`） | 5.3-4、验收 6 |
  | 3 | `prev.last_as_of >= as_of` | False | False（同一份净值不重复判定） | 5.3-8、验收 4/8 |
  | 4 | `action == prev.last_action` | False | True（只推进 `last_as_of`） | 5.3-1 |
  | 5 | `action in {'reduce','sell'}` | **True** | True（`changed_on=as_of`） | 验收 2/3 |
  | 6 | 其余（`buy`/`hold` 且与旧值不同） | False | True（`changed_on=as_of`） | 5.3-3、验收 5 |

  第 6 条是关键：**不通知但必须更新快照**，否则「sell → hold → 又 reduce」的第三次会被当成"一直没变"而漏报（验收 5 逐字钉住这条）。

---

## 5. 时序图

```mermaid
sequenceDiagram
    autonumber
    participant CRON as APScheduler<br/>(22:45 strategy_signal)
    participant JOB as StrategySignalJob
    participant FAM as families 表
    participant DP as DataProvider
    participant DIAG as diagnosis.diagnose_holdings
    participant SS as signal_state
    participant TABLE as strategy_signal_states
    participant NS as notification_service
    participant NT as notifications 表

    CRON->>JOB: run_sync_job(spec) → job.run()
    JOB->>JOB: run_day = today_shanghai()
    loop 家庭 keyset 分页(page=200, 上限 2000)
        JOB->>FAM: SELECT id FROM families WHERE id > last_id ORDER BY id LIMIT 200
        FAM-->>JOB: family_ids
        loop 每个 family_id（独立事务）
            JOB->>DP: holdings(family_id)
            DP-->>JOB: [] ⇒ skipped，continue
            JOB->>DIAG: diagnose_holdings(provider, family_id)
            DIAG->>DP: nav_series(symbol, limit=260)
            DP-->>DIAG: (SeriesPoint..., as_of=D_n)
            DIAG-->>JOB: items[] + signals[](action, as_of)
            JOB->>SS: load_states(db, family_id, [(symbol, code)...])
            SS->>TABLE: SELECT ... WHERE family_id=? AND (symbol,code) IN (...)
            TABLE-->>SS: prev rows（一次批读）
            SS-->>JOB: dict[(symbol,code)] → SignalStateRow
            loop 每个 signal
                JOB->>SS: decide_transition(prev, action, as_of, run_day)
                SS-->>JOB: TransitionDecision(should_notify, write_state, ...)
            end
            JOB->>SS: collect → candidates（含 title/body/dedup_key）
            alt 有跃迁
                JOB->>NS: emit_many(db, family_id, candidates) 只 flush
                NS->>NT: SELECT dedup_key（去重）
                NS->>NT: INSERT（flush，未提交）
            end
            loop 每个 write_state=True 的判定
                JOB->>SS: upsert_state(...) 只 flush
                SS->>TABLE: UPDATE / INSERT（flush，未提交）
            end
            JOB->>JOB: db.commit() 通知 + 快照同一事务一起落地
        end
    end
    JOB-->>CRON: {status, stats} — families_scanned / signal_created / states_written / skipped_same_asof / skipped_no_holding / failed / errors[]
    Note over JOB,CRON: 任一家庭异常 ⇒ 仅该家庭 rollback，其余照常；<br/>job 从不外抛，run_sync_job 兜住一切
```

请求路径（同一段业务，事务由请求收尾提交）：

```mermaid
sequenceDiagram
    autonumber
    participant UI as 策略配置页（「立即检查提醒」）
    participant VIEW as POST /api/strategy/engine/reminders/refresh/
    participant AR as allocation_reminders
    participant SA as signal_alerts
    participant TEARDOWN as teardown_request_session

    UI->>VIEW: POST ?threshold=5
    VIEW->>AR: refresh_reminders(db, fid, threshold_pct)（既有，不改）
    AR-->>VIEW: allocation_created
    VIEW->>SA: refresh_signal_alerts(db, fid)
    SA->>SA: 读快照 → 判跃迁 → emit_many(flush) → upsert_state(flush)
    SA-->>VIEW: {created, skipped, states_written}
    VIEW-->>UI: {created, allocation_created, signal_created}
    UI->>TEARDOWN: 响应返回后
    TEARDOWN->>TEARDOWN: session.commit() 一个请求一个事务
```

---

## 6. 接口契约变更

### 6.1 `POST /api/strategy/engine/reminders/refresh/`

**Before**

```json
{ "data": { "created": 2 }, "message": "ok" }
```

**After**

```json
{ "data": { "created": 3, "allocation_created": 2, "signal_created": 1 }, "message": "ok" }
```

- `created = allocation_created + signal_created`（**向后兼容**：老调用方读 `created` 仍得总数）。
- `signal_created` 只统计跃迁新建条数（被 `dedup_key` 吞掉的不计）。
- `threshold` 只作用于配比段，信号段不吃阈值。
- **代价须知**：这个按钮以前只扫配比（几次聚合查询），现在多跑一遍全持仓诊断（每标的 1 次净值区间查询 + 60 行以上）。它是**用户显式点击**的低频操作（不是页面加载路径），可接受；`GET /diagnosis/` 的延迟量级就是它的量级。**不要**把它挪进任何 GET 或页面挂载逻辑。

**连带改动点**（主理人审查意见 2，逐条列出）：

| # | 文件 | 改动 |
|---|---|---|
| 1 | `backend/app/domains/strategy/engine/views.py:86` | 响应体三键；`refresh_reminders()` 内先调 `allocation_reminders.refresh_reminders()`、再调 `signal_alerts.refresh_signal_alerts()` |
| 2 | `frontend/src/api/strategyEngine.ts:221-227` | 返回类型 `{ created: number }` → `{ created: number; allocation_created: number; signal_created: number }` |
| 3 | `frontend/src/views/asset/strategy-config/useStrategyConfig.ts:98-111` | 提示文案：`created>0` → `新增 ${created} 条提醒（配比 ${allocation_created}、状态变化 ${signal_created}），可在右上角铃铛查看`；`created==0` → **`当前没有新的提醒`**（原文案「当前没有越线的配比」在引入信号段后不再准确，必须改） |
| 4 | `frontend/src/views/asset/strategy-config/components/AllocationTargetCard.vue` | 按钮文案 `立即检查提醒` → 保持；**结果提示**在 composable，组件不动（按钮带 `:loading="reminderRefreshing"` 已有） |
| 5 | 回归测试 | 后端：`tests/domains/strategy/test_engine_reminders_api.py`（新建）断言三键存在、两个分项互不串味（构造 1 配比越线 + 1 跃迁 ⇒ `allocation_created=1, signal_created=1, created=2`）；前端：`__tests__/useStrategyConfig.spec.ts`（新建）断言两种文案分支；e2e：点一次按钮后提示含「新增」 |

### 6.2 `GET /api/strategy/engine/diagnosis/`（P1-2，非破坏）

signal 对象新增**可选**字段：

```json
{ "strategy_code": "trend_following", "action": "reduce", "as_of": "2026-11-28",
  "state_since": "2026-11-28" }
```

`state_since`：快照里该 `(symbol, strategy_code)` 的 `changed_on`；快照无记录（首次运行前、或该标的长期 `watch`）时为 `null`。前端类型声明为 `state_since?: string | null`，为 `null` 时**不渲染**该句（不猜、不编）。

### 6.3 端点约定

无新增端点，仍全部尾斜杠。改完跑 `python scripts/check_api_conventions.py --write`（在 worktree 内）。

---

## 7. 前端数据流与组件职责

### 7.1 谁持有状态、谁发请求

```
index.vue（页面编排，229 → ~232 行）
└─ useStrategyConfig.ts
   ├─ useAllocationTargets(portfolioId)      ← 既有，只改 refreshReminders 文案
   └─ useStrategyDiagnosis()                 ← 权威状态源
      ├─ diagnosis / behavior / strategies / diagnosisLoading / diagnosisError
      ├─ selectedStrategyCodes: string[] | null   （null = 未初始化/全选）
      ├─ statusFilter: 'all' | 'alerting'
      ├─ visibleItems: computed(() => filterDiagnosisItems(diagnosis.items, statusFilter))
      ├─ requestSeq（闭包变量，不发响应式）
      ├─ onStrategyChange(codes)   ← 用户交互才调，内部请求 + 序号
      └─ resetFilters()            ← P1-3「重置筛选」

StrategyDiagnosisCard.vue（105 → ~135 行，只做四态分派与布局）
├─ StrategyFilterBar.vue（新，~90 行）    受控展示，emit('change')
├─ BehaviorOverviewBar.vue（新，~80 行）  总览横条（从 DiagnosisSignalList 移出）+「（全量口径）」
└─ DiagnosisSignalList.vue（297 → ~210 行）只保留逐标的列表
   └─ MetricLabel.vue（新，~60 行）       显示名 + ⓘ 按钮（aria-expanded）+ 展开解释
```

- **发请求的只有 composable**；组件拿到的都是 `props` + `emit`。理由：`loading` 与请求序号必须同一处持有（§2.4）。
- **状态筛选是纯本地 `computed`**，不发请求（PRD §6.3）。
- **总览横条与筛选解耦**：`BehaviorOverviewBar` 数据源恒为 `behavior.summary`（全量口径），末尾固定加注「（全量口径）」；它**不接收** `visibleItems`，从结构上杜绝"随筛选重算"。
- **行显示规则**（回应主理人审查意见 1，按真实后端行为重写）：

  | 情形 | 真实行为 | 显示规则 |
  |---|---|---|
  | 选中策略下该标的有 ≥1 条信号 | `diagnose_symbol` 对每个 code 都 `evaluate()`，含 `watch` ⇒ 正常情况**永不为空** | 整行渲染 |
  | `signals` 为空（**只**发生在传入了 registry 里不存在/不可运行的 code 时，`registry.get(code) is None → continue`） | 病态路径 | 整行不渲染（保留为兜底规则，不再是主路径） |
  | 「只看需关注」且该标的信号全是 `buy`/`hold` | 过滤器后为空 | 整行不渲染（含行为画像行） |
  | 「只看需关注」且该标的只有 `watch`（样本不足） | `watch ∉ {reduce,sell}` ⇒ 被筛掉 | **整行不渲染**；「样本不够」胶囊随行消失（切回「全部」可见）。这是用户显式收窄的结果，不做「保留壳显示 0 条」 |
  | 「全部」档 + 样本不足 | `action='watch'` | 行照常渲染，胶囊显示「样本不够」，解释「这只标的净值点少于 60 个，这一行不给结论」 |

- **四态优先级**（PRD §6.6 不得混用）：
  `loading` → `error`（+重试）→ `items.length === 0`（还没有持仓）→ `visibleItems.length === 0`（**当前筛选下没有匹配的信号** + 「重置筛选」）→ 列表。

### 7.2 文案落点（PRD 第四节 19 行全部集中在 `diagnosisModel.ts`）

| 常量 | 键 → 值 | 用途 |
|---|---|---|
| `ACTION_LABELS` | `buy→买入区间` … `watch→观望` | 状态词（**中性，不改**，后端契约）；2026-12-11 起**只用于筛选标签与跨语言比对**，站内消息改用显示名（#3556） |
| `ACTION_DISPLAY` | `reduce→跌破短期线、趋势走弱` 等 5 行 | 状态词的人话显示名（4.2 表）；后端 `signal_alerts.py` 有同内容第二份，由 `test_signal_alerts_copy.py` 逐字比对 |
| `ACTION_EXPLAINS` | 5 行 ≤40 字解释（含 5 日卖出确认） | 点击展开；消息正文的破折号解释句也取它 |
| `METRIC_LABELS` | `early_exit_cost→早卖的得失`、`chase_buy_ratio→追高买入的比例`、`avg_hold_days→平均拿了几天`、`actual_vs_hold→拿住不动差多少`、`trade_count→N 笔买卖`、`dominant_style→你实际在怎么做` | 4.1 表 |
| `METRIC_EXPLAINS` | 同上 11 行解释 | 点击展开 |
| `CLASSIFIED_LABELS` | 短线频繁交易→拿得短、换手快 … 样本不足→样本不够，先不下结论 | 4.1 后 5 行 |
| `STATUS_FILTER_LABELS` | `all→全部`、`alerting→只看需关注`，附注「= 跌破短期线 / 跌破长期线」 | 筛选区；附注 2026-12-11 改显示名（原「减仓区间 + 离场区间」是契约词，会与消息新措辞二次错位） |

`DiagnosisSignalList`/`MetricLabel` 里**不写裸中文字符串**（PRD 4.3 明文要求）。

### 7.3 通知中心深链（回应主理人审查意见 3）

> **2026-12-11 改判，已实现（#3557）**。本节原结论是「不做」，理由是「最小形态只跳不筛＝半成品」。
> 用户实测反馈（收到 011452 的跃迁提醒、点开只能标已读）把「不做」的代价摆了出来：
> 提醒与页面之间没有可追溯的链接，用户核对成本 = 进页面 + 选策略 + 列表里找行。
> 保留原文作决策轨迹，实现在下方。

**当初不做，理由**：`lay-notice/index.vue:90` 的 `deeplinkTarget()` 只覆盖 `report`/`rebalance`。给 `strategy` 加一条深链，最小形态是 `return "/asset/strategies"`（1 行 + 1 单测），但那是 PRD §八 明确否掉的「半成品跳转」：跳到页面后用户仍要自己找那只标的，且页面默认「全策略 + 全部状态」，点击不会带来任何定位收益。**要做成有用**的深链需要：路由 query `?symbol=&strategy=` + 诊断页读 query 当初始筛选（与「默认全选」冲突，要新定「一次性深链参数」语义）+ `useStrategyConfig` 增加入参 + 2 个测试。

**2026-12-11 的实现（#3557）**——正是把上面那四件事一次做完：

| 要素 | 落点 | 关键口径 |
|---|---|---|
| 目标 URL | `frontend/src/layout/components/lay-notice/deeplink.ts` | `/asset/strategies?symbol=<symbol>&strategy=<code>`；`source_key` 用 `lastIndexOf(':')` 切，缺一侧返回 `null`（不带着半截参数跳） |
| 读 query | `strategy-config/index.vue` | `parseFocusQuery(route.query)`；**同路由再点一条消息**（只变 query）也要跟上：`watch(route.query)` 且按解析结果比较，避免 `replace` 后自触发重载 |
| 一次性深链参数语义 | `useStrategyDiagnosis(focus)` | `focus.strategy` 首屏**直接带 code 请求**（不先全量再筛）；`focus` 只在首屏与 `resetFilters` 生效，后者同时清焦点 |
| 可发现性 | `StrategyDiagnosisCard` 的提示条 | 筛选被 URL 改动**必须明写**「来自提醒：只显示『X』」+「查看全部」——这是 PRD §6.2「反对信号悄悄变少」的合法例外，不是豁免 |
| 定位 | `useRowHighlight.ts` | `scrollIntoView({block:'center'})` + `focus({preventScroll:true})`；只在**换标的**时执行一次，刷新不抢用户滚动位置 |
| 回归 | e2e `strategy-deeplink.spec.ts` 3 条 + 单测 4 条 | 含「不带 query 打开行为与改造前一致」 |

**仍未做（刻意）**：`system` / `watchlist` 类没有落地页，点击只标已读——用户 2026-12-11 明确认可
「没有跳转目标的，UI 上标记已读就可以了」。不要把「无目标」实现成「跳到首页」。

---

## 8. 文件清单

### 后端（新增）

| 路径 | 职责 | 规模上限 |
|---|---|---|
| `backend/app/services/strategy_engine/signal_state.py` | 快照仓储 + `decide_transition` 纯函数 + `attach_state_since` | NEW_FILE_LIMITS 800/120/20 |
| `backend/app/services/strategy_engine/signal_alerts.py` | 跃迁 → 通知候选 → `emit_many`；消息模板与 `ACTION_LABELS` | 同上 |
| `backend/app/services/sync/jobs/strategy_signal_job.py` | `StrategySignalJob`：家庭分页、逐家庭事务、stats | 同上 |

### 后端（修改）

| 路径 | 改动 |
|---|---|
| `backend/app/domains/strategy/models.py` | 新增 `StrategySignalState` |
| `backend/app/core/db_factory.py` | `DATA_DOMAIN_REGISTRY` 加一行 |
| `backend/app/core/notification_categories.py` | 枚举 + STRATEGY 集合 |
| `backend/app/domains/notification/models.py` | `source_type` 注释示例改名 |
| `backend/app/services/sync/orchestrator.py` | import + `self.jobs['strategy_signal']` + `build_execution_plan` 一行 |
| `backend/app/services/daily_scheduler.py` | 2 个 ENV 常量 + `_JOB_TEMPLATES` 一项 + `REST_DAY_JOB_NAMES` |
| `frontend` 无关；`backend/app/domains/strategy/engine/views.py` | 响应三键 + `state_since` 注入 |

### 后端（测试，新增）

`backend/tests/services/strategy_engine/test_signal_state.py`、`test_signal_alerts.py`、`backend/tests/services/test_strategy_signal_job.py`、`backend/tests/domains/strategy/test_engine_reminders_api.py`

### 前端（新增）

| 路径 | 职责 |
|---|---|
| `frontend/src/views/asset/strategy-config/components/StrategyFilterBar.vue` | 策略多选 + 状态两档（受控） |
| `.../components/MetricLabel.vue` | 显示名 + ⓘ（`aria-expanded`）+ 点击展开解释 |
| `.../components/BehaviorOverviewBar.vue` | 总览横条（全量口径） |
| `.../__tests__/diagnosisFilter.spec.ts` | 过滤/四态/文案表单测 |
| `.../__tests__/useStrategyConfig.spec.ts` | 请求序号、默认全选不触发请求、提示文案 |

### 前端（修改）

`api/strategyEngine.ts`（响应类型 + `getEngineDiagnosis(codes?)` 重复参数 + `state_since`）、`useStrategyConfig.ts`（筛选态 + 序号 + 文案）、`components/StrategyDiagnosisCard.vue`（四态 + 插筛选区）、`components/DiagnosisSignalList.vue`（瘦身 + 文案）、`components/diagnosisModel.ts`（6 张文案表 + `filterDiagnosisItems`）

### 文档

`docs/design/strategy-signal-alert-design.md`（本文）、`docs/design/index.md`（**必须**加一行：`check_design_doc_index.py` 要求 `docs/design/*.md` 与索引表集合相等，漏登记 CI 直接红）

---

## 9. 任务列表

> 5 个任务，每个可独立交付、独立验收；子步骤为团队内的执行细目。

| # | 任务 | 涉及文件数 | 依赖 | 优先级 |
|---|---|---|---|---|
| T01 | 数据面：模型 + 域登记 + 分类枚举 + 跃迁判定服务 | 5 | — | P0 |
| T02 | 通知生产 + 调度注册（含多家庭遍历与逐家庭事务） | 4 | T01 | P0 |
| T03 | 视图/接口：响应三键 + `state_since` | 1 | T01, T02 | P0 |
| T04 | 前端：API 层 + composable + 筛选组件 + 文案 | 8 | T03 | P0（P1-2/P1-3 子项可延后） |
| T05 | 测试与收尾：单测 + e2e + 守卫基线回写 + 文档索引 | 9 | T01–T04 | P0 |

```mermaid
graph LR
  T01 --> T02 --> T03 --> T04 --> T05
  T01 --> T03
```

### T01 · 数据面（模型 / 域登记 / 分类枚举 / 跃迁判定）

**目标**：表能建、枚举能查到、跃迁判定成为可单测的纯函数。

1. `backend/app/domains/strategy/models.py`：加 `StrategySignalState`（§3.1 逐字）。
2. `backend/app/core/db_factory.py`：`DATA_DOMAIN_REGISTRY['strategy_signal_states'] = DOMAIN_USER`（紧邻 `target_allocations`）。
3. `backend/app/core/notification_categories.py`：`STRATEGY_SIGNAL = 'strategy_signal'`；`CATEGORY_SOURCE_TYPES[STRATEGY]` 加它。
4. `backend/app/domains/notification/models.py`：`source_type` 注释 `trend_signal` → `strategy_signal`。
5. 新建 `backend/app/services/strategy_engine/signal_state.py`：

```python
LAST_ACTIONS: tuple[str, ...] = ('buy', 'hold', 'reduce', 'sell')
ALERT_ACTIONS: frozenset[str] = frozenset({'reduce', 'sell'})

@dataclass(frozen=True)
class SignalStateRow: symbol: str; strategy_code: str; last_action: str
                        changed_on: date; last_as_of: date

@dataclass(frozen=True)
class TransitionDecision: should_notify: bool; write_state: bool
                          resolved_action: str; changed_on: date
                          skip_reason: str | None

def load_states(db, family_id: int, keys: Sequence[tuple[str, str]]) -> dict[tuple[str, str], SignalStateRow]
def decide_transition(*, prev: SignalStateRow | None, action: str, as_of: date, run_day: date) -> TransitionDecision
def upsert_state(db, family_id: int, *, symbol: str, strategy_code: str, action: str,
                 changed_on: date, as_of: date) -> str          # 'inserted' | 'updated' | 'unchanged'
def attach_state_since(db, family_id: int, data: dict) -> dict   # P1-2，只改 data、不写库
```

**验收**
- `python -m pytest backend/tests/services/strategy_engine/test_signal_state.py -q` 全绿，且至少 8 条用例逐条对应 PRD 5.3 的 8 个场景（序号即 PRD 条目号）；
- `python -c "from app.core.db_factory import DATA_DOMAIN_REGISTRY as R; assert R['strategy_signal_states']=='user'"`；
- `python -c "from app.core.notification_categories import category_of, NotificationSourceType as T; assert category_of(T.STRATEGY_SIGNAL).value=='strategy'"`；
- `python scripts/guard_service_size.py` 绿（`notification_categories` / `db_factory` 基线同 PR 回写）。

### T02 · 通知生产 + 调度注册

**目标**：一次扫描 = 一次批量读快照 + 一批通知 + 一批快照更新，事务原子，家庭隔离。

1. 新建 `backend/app/services/strategy_engine/signal_alerts.py`：

```python
SOURCE_TYPE = NotificationSourceType.STRATEGY_SIGNAL.value          # 'strategy_signal'
REMINDER_LEVEL = 'P1'
ACTION_LABELS = {'buy': '买入区间', 'hold': '持有区间', 'reduce': '减仓区间',
                 'sell': '离场区间', 'watch': '观望'}     # 契约词；消息层另用 ACTION_DISPLAY / ACTION_EXPLAINS（2026-12-11，#3556）

def build_signal_message(*, name: str, symbol: str, strategy_name: str,
                         from_action: str, to_action: str, as_of: date,
                         facts: str = '') -> tuple[str, str]   # facts 形如 ' 1.1234（60 日线 1.1567）'，取不到则省略
def collect_transitions(*, items: list[dict], decisions, states, strategy_names: dict[str, str],
                        run_day: date) -> list[dict]
def refresh_signal_alerts(db, family_id: int, *, data: dict | None = None,
                          run_day: date | None = None) -> dict[str, int]
    # data 为空时内部调 diagnose_holdings(DataProvider(db), family_id)；
    # items 为空 ⇒ 直接返回全 0（不重复查 holdings）
    # 返回 {'created': int, 'skipped_same_asof': int, 'states_written': int}
```

要点：复用 `diagnose_holdings()`；`dedup_key = build_dedup_key(SOURCE_TYPE, f'{symbol}:{strategy_code}', run_day)`；`source_key = f'{symbol}:{strategy_code}'`；**先 `emit_many` 后 `upsert_state`，全程只 flush**（§2.3）。

2. 新建 `backend/app/services/sync/jobs/strategy_signal_job.py`：`class StrategySignalJob(SyncJob)`，`get_name() -> 'strategy_signal'`，覆写 `run(full_sync=False, targets=None)`（仿 `PeriodicReviewJob`：`NullAdapter()` 占位、`self._family_id_pages(200)` 生成器、逐家庭 `try/commit/except rollback`、`self.status`/`self.stats`/`_build_result()`），四段抽象方法给**有语义**的实现（`_fetch_data` 返回家庭页、`_validate_data` 过滤空家庭、`_deduplicate` 按 `(symbol,code,as_of)` 归并、`_save_data` 调 `refresh_signal_alerts`），`run()` 直接调它们，不留空实现。
3. `backend/app/services/sync/orchestrator.py`：import + `self.jobs['strategy_signal'] = StrategySignalJob(self.db)` + `build_execution_plan()` 里 `('strategy_signal', [])` 放在 `('asset_snapshot', [])` 之前。
4. `backend/app/services/daily_scheduler.py`：`ENV_SIGNAL_ALERT_ENABLED` / `ENV_SIGNAL_ALERT_CRON` / `DEFAULT_SIGNAL_ALERT_CRON='45 22 * * *'` / `_JOB_TEMPLATES` 一项（`target_kind=None`）/ `REST_DAY_JOB_NAMES` 加 `'strategy_signal'`。

**验收**
- `python -m pytest backend/tests/services/test_strategy_signal_job.py -q`：①3 家庭中第 2 个抛异常 ⇒ 家庭 1、3 的通知与快照仍在库（逐家庭事务）；②同家庭跑两次 ⇒ 第二次 `signal_created=0`、`skipped_same_asof>0`；③空持仓家庭计 `skipped_no_holding`；
- `python scripts/guard_job_schedule_coverage.py` 绿（新 job 必须同时出现在 `_JOB_TEMPLATES`）；`python scripts/guard_service_size.py` 绿（两份基线同 PR 回写）；
- 断言 `'strategy_signal' in [s.job_name for s in load_config({}).jobs]` 与 `'strategy_signal' in ROLLUP/PLAN`（`build_execution_plan({})` 含它）。

### T03 · 视图与接口

**目标**：一个端点给三键，诊断响应带 `state_since`，视图不加厚。

1. `backend/app/domains/strategy/engine/views.py`：

```python
@strategy_engine_bp.post('/reminders/refresh/')
def refresh_reminders():
    ...
    with get_db() as db:
        allocation_created = reminder_service.refresh_reminders(db, get_family_id(), threshold_pct=threshold)
        signal_result = signal_alerts.refresh_signal_alerts(db, get_family_id())
    signal_created = signal_result['created']
    return jsonify({'data': {'created': allocation_created + signal_created,
                             'allocation_created': allocation_created,
                             'signal_created': signal_created}, 'message': 'ok'})
```

`get_holdings_diagnosis()` 末尾加一行 `data = signal_state.attach_state_since(db, family_id, data)`（在 `with get_db() as db` 块内，紧跟 `diagnose_holdings`）。

**验收**
- `python -m pytest backend/tests/domains/strategy/test_engine_reminders_api.py -q`；
- `python scripts/check_view_thickness.py` 绿（`engine/views.py` ≤400 行、`orm_queries` ≤10、`commit` 0 次）；
- `python scripts/check_api_conventions.py --write` 后在 `git diff` 里**无**路由变更；
- `python scripts/guard_layer_direction.py` 绿（视图不得 import `sync.jobs`）。

### T04 · 前端

**目标**：筛选可用、竞态可控、四态不混、文案全部落常量。

1. `api/strategyEngine.ts`：`getEngineDiagnosis(codes?: string[])` 用 `{ params: { strategy: codes } }` 传重复参数（axios 对数组默认 `strategy[]=`，需显式 `paramsSerializer` 或改用 `URLSearchParams`——**实现时先确认 `http` 封装的数组序列化形态**，否则后端 `getlist('strategy')` 一个都收不到）；`EngineSignal` 加 `state_since?: string | null`；`refreshStrategyReminders` 返回类型改三键。
2. `useStrategyConfig.ts`：`useStrategyDiagnosis` 加 `selectedStrategyCodes`/`statusFilter`/`visibleItems`/`requestSeq`/`onStrategyChange`/`resetFilters`/`syncSelection`；请求序号按 §2.4；`refreshReminders` 文案按 §6.1。
3. 新建 `StrategyFilterBar.vue`（`el-select` 多选 `collapse-tags` + `el-radio-group` button 两档；`md` 以下两行各占满宽、策略在上）。
4. 新建 `MetricLabel.vue`（`<button :aria-expanded>` 点击切换；**不用 hover / 长按**）。
5. 新建 `BehaviorOverviewBar.vue`（总览横条 + 「（全量口径）」）。
6. `StrategyDiagnosisCard.vue` 四态 + 插入筛选区；`DiagnosisSignalList.vue` 瘦身 + 接 `MetricLabel`；`diagnosisModel.ts` 六张文案表 + `filterDiagnosisItems(items, status)`。
7. 样式：字号只用 `var(--text-*)`；颜色只用 design token；属性顺序遵 `stylelint order/properties-order`；跑 `prettier`。

**验收**
- `pnpm --dir frontend run vitest run src/views/asset/strategy-config` 全绿；
- `node scripts/check_vue_size.mjs --threshold 400`：`strategy-config/index.vue`、`StrategyDiagnosisCard.vue`、`DiagnosisSignalList.vue`、`StrategyFilterBar.vue`、`MetricLabel.vue` 全部 <400；
- `pnpm --dir frontend run lint:style` / `lint:ts` 绿（含 `guard_ts_any`：禁 `any`）；
- 单测钉住：①`syncSelection` 不触发请求（spy `getEngineDiagnosis` 调用次数不变）；②连点 3 次只采纳最后一次（旧 promise 后 resolve 不覆盖 `diagnosis`）；③清空勾选不发请求且 `visibleItems=[]`；④四态按优先级只出现一种；
- 文案单测：19 行对照表逐行比对（`METRIC_LABELS`/`METRIC_EXPLAINS`/`ACTION_DISPLAY`/`CLASSIFIED_LABELS`），每条解释 `length <= 40`。

### T05 · 测试与收尾

1. 后端单测：`test_signal_state.py`（8 场景）、`test_signal_alerts.py`（消息字段逐项断言：标题含标的与策略名、正文含 `as_of`/前后状态/「不是买卖建议」；同标的两策略 ⇒ 2 条且 `dedup_key` 不同）、`test_strategy_signal_job.py`、`test_engine_reminders_api.py`。
2. **跨语言文案契约**（可选但推荐）：`test_signal_alerts_copy.py` 读 `frontend/src/views/asset/strategy-config/components/diagnosisModel.ts`，正则抽出 `ACTION_LABELS` 与后端 `signal_alerts.ACTION_LABELS` 比对；文件不存在时 `pytest.skip`。
3. 前端 e2e：`frontend/e2e/strategy-signal-filter.spec.ts`——勾 2 个策略 → 请求 URL 含 2 个 `strategy=`；切「只看需关注」→ 仅 `reduce`/`sell` 行且横条四项数值逐字不变；筛到空 → 6.6 专属文案且**不出现**「还没有持仓」；快速连点 3 次 → 列表与最后一次一致。
4. 合规 grep（PRD §7.14）：`建议买入|建议卖出|应该买|应该卖|赶紧` 在 `frontend/src/views/asset/strategy-config/`、`backend/app/services/strategy_engine/`、以及 `signal_alerts.build_signal_message` 产出中命中 **0**。
5. 守卫收尾：`python scripts/guard_service_size.py --report` 回写 4 份基线 + 历史注释追加一行；`python scripts/check_view_thickness.py --report`（若视图超基线）；`python scripts/guard_job_schedule_coverage.py`；`python scripts/check_design_doc_index.py`（本文已登记 index）。
6. 文档：`docs/design/index.md` 加一行（状态「设计定稿，待实现」）；若 `.env.example` 有 `SCHEDULER_*` 段，补 `SCHEDULER_SIGNAL_ALERT_ENABLED` / `_CRON`（`guard_scheduler_env_example.py` 会查）。

**验收**：`python -m pytest backend/tests -q -k "signal or reminder"` 全绿；`pnpm --dir frontend run test` 全绿；上列守卫脚本退出码全 0；PRD §七 15 条验收标准逐条有对应测试用例（在 PR 描述里列表勾选）。

---

## 10. 共享知识（跨文件约定）

1. **常量与命名**
   - `NotificationSourceType.STRATEGY_SIGNAL = 'strategy_signal'`（PRD 定名，勿写 `trend_signal`）。
   - `SOURCE_TYPE`（本地常量）/ `REMINDER_LEVEL = 'P1'` / `category = NotificationCategory.STRATEGY.value`（`'strategy'`）。
   - 表名 `strategy_signal_states`、唯一键名 `uq_strategy_signal_state`、job 名 `strategy_signal`。
   - 环境变量 `SCHEDULER_SIGNAL_ALERT_ENABLED` / `SCHEDULER_SIGNAL_ALERT_CRON` / `SCHEDULER_SIGNAL_ALERT_MAX_FAMILIES`。
2. **去重键格式**：`strategy_signal:{symbol}:{strategy_code}:{run_day}`，`run_day = today_shanghai().isoformat()`。长度校验：`15 + 1 + 32 + 1 + 48 + 1 + 10 = 108 ≤ 120`（`dedup_key` 列宽）。**`strategy_code` 超过 42 字符会顶破 120**，届时改 `sha1` 前 12 位——写进 `signal_alerts.py` 注释。
3. **时间口径**：`as_of = signal.as_of or run_day`（写快照与正文）；`run_day = today_shanghai()`（去重键）。**两者不同源是刻意的**（PRD 附录 A 末段），不要在实现里统一。
4. **`last_as_of` 用 `>=` 比较**，不是 `==`。
5. **`watch` 永不入表**：`LAST_ACTIONS` 不含 `watch`；`decide_transition` 第 1 条即短路。
6. **写入顺序不可换**：`emit_many(flush)` → `upsert_state(flush)` →（请求 teardown / job 逐家庭）`commit`。
7. **服务层禁止 `commit()`**（`core/database.py:427` 明文）；只有 job 与请求收尾可以提交。
8. **文案唯一出口**：页面文案全部在 `diagnosisModel.ts`，消息文案全部在 `signal_alerts.py`，组件里禁裸中文串。改文案必须同改两处并跑 `test_signal_alerts_copy.py`——**三对**都要一致（2026-12-11 起）：`ACTION_LABELS`（契约词，筛选标签与比对用）、`ACTION_DISPLAY`（消息与页面胶囊都显示它）、`ACTION_EXPLAINS`（页面展开句，消息正文引用同一句）。
9. **合规禁词**：标题/正文/解释禁「建议买入 / 建议卖出 / 应该买 / 应该卖 / 赶紧 / 赶快」；预警正文固定含「不是买卖建议」与「同一状态持续期间不再重复提醒」（2026-12-11 起后者独立成句并附指向页面的说明）。
10. **前端请求**：`strategy` 走重复 query 参数；`codes` 为空数组时**不发请求**；程序回填选择不触发请求（事件驱动，不用 `watch`）。
11. **不许新增 `any`**（`guard_ts_any.mjs`）、不许裸 `font-size` 数字（`check_css_vars.mjs`）。

---

## 11. 待明确事项（需 owner 拍板，≤2）

1. **「只看需关注」下样本不足的标的整行消失，是否可接受？**
   PRD §6.4 只写了「signals 为空 → 不渲染」，没覆盖「只有 `watch`」这一真实主场景。本设计取「整行消失」（含行为画像行），因为 `watch` 不是需关注状态；代价是用户切到该档后看不到「这只样本不够」的提示，得切回「全部」才知道。若 owner 要求保留，则改为「行保留、信号区显示『样本不够，暂不判定』」，实现上多一条 `if`，但会削弱筛选的收窄效果。

2. **调度时点 22:45 的用户体感（PRD §9.1 的原始提问）。**
   本设计固定 22:45，并靠 `last_as_of` 幂等保证「净值没到就不判定」。若要求「当晚就看到」，把 cron 提前到 21:40 会有「部分标的当天净值未落 ⇒ 今天没判、明天补判」的缺口（补判时 `as_of` 仍是 T-1，消息延迟一天但不会丢）。不改判据只改 cron 即可，属配置项；若要在 job 内「等净值就绪」（像 `periodic_review` 那样按交易日判就绪），则需新增就绪判据与一次重试，属另一张卡。

---

## 12. 对主理人审查意见的逐条回应

| # | 意见 | 本设计的处置 |
|---|---|---|
| 1 | §6.4「signals 为空 → 整行不渲染」与后端行为不符 | 已按真实行为重写（§7.1 表）：主路径**永不为空**（每个 code 都 `evaluate()`，含 `watch`）；空数组只在传入不可运行 code 时出现，保留为兜底；「只看需关注」下 `watch` 与 `buy`/`hold` 一视同仁被筛掉、整行消失；「全部」档正常显示并带「样本不够」胶囊 |
| 2 | `{created}` 三键变更破坏前端类型与文案 | §6.1 列了 5 个改动点（视图 / API 类型 / composable 文案 / 组件不动 / 3 类回归测试），并明确「`created` = 两项之和」保持向后兼容；`created==0` 的提示文案必须改（原文案提配比，已不准确） |
| 3 | 通知中心无策略类深链 | ~~§7.3 明确**不做**~~ **2026-12-11 改判，已实现（#3557）**：用户实测「点开只能标已读」证明「不做」的代价比「半成品」更高。§7.3 已改写为「做了什么 / 缺哪一半就补哪一半」，原决策轨迹保留 |
| 4 | `notification_categories.py` 是枚举唯一出口；`source_type` 注释要对齐 | §3.3 + T01 步骤 3/4：枚举、`CATEGORY_SOURCE_TYPES[STRATEGY]` 同步；`notification/models.py` 与 `frontend/src/api/notification.ts` 的注释示例统一改为 `strategy_signal` |
| 5 | `watch` 不覆盖快照会不会让快照永久停旧值 | **不会**。只要出现一次真实判定（非 `watch`），第 6 条分支就会更新快照（含 `buy`/`hold`），下一轮 `last_as_of` 也随之推进。真正的残留风险是「长期 `watch` 期间 `changed_on` 停在很旧的日期」，处置：P1-2 的「自 X 日起」在 `state_since` 为 `null`（无快照）或当前诊断 `action === 'watch'` 时**不渲染**该句，避免展示可能过期的起始日（不猜、不编） |
