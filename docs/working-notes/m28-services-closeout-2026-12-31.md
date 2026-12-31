# M28 服务层架构重构收口验收（2026-12-31）

> 里程碑：#28 `M28 服务层架构重构 Services Architecture`
> 总索引与执行约定：#4280　收口卡：#4279　步骤卡：#4273 ~ #4278
> 验收基线：`dev` @ `f364092e1`（PR #4306、#4307 合入后）

## 1. 五条收口判据逐条核对

| # | 判据（里程碑 #28 描述） | 结论 | 证据 |
|---|---|---|---|
| 1 | `backend/app/services/` 顶层 `.py` 只剩 `__init__.py` | ✅ | `ls backend/app/services/*.py` → 仅 `__init__.py`；`python scripts/guard_services_top_level.py` → `OK: services 顶层零模块（顶层仅 1 个 __init__.py）` rc=0 |
| 2 | `daily_scheduler`（1661 行）/ `summary_service`（1496 行）/ `penetration`（950 行）完成拆分并进入对应包 | ✅ | 拆入 `services/scheduler/`（10 文件 / 2901 行）、`services/summary/`（11 文件 / 1861 行）、`services/penetration/`（6 文件 / 1107 行），包内每个文件均满足 `NEW_FILE_LIMITS`（见 §2） |
| 3 | 架构守卫升级：顶层零模块 + 依赖方向矩阵 + 包级/文件级体量基线只减不增，全部有回归网/变异探针 | ✅ | 四个守卫在 `dev` 上全绿（见 §3）；回归网 115 passed（见 §5） |
| 4 | `docs/spec/architecture.md` 与 `AGENTS.md` 同步服务层分层与允许依赖矩阵 | ✅ | `architecture.md` §6.2（分层图 / 依赖矩阵 / 命名规范 / 顶层零模块 / 存量冻结基线）；`AGENTS.md` 服务层 bullet 与目录树注释 |
| 5 | 步骤 1~6 卡全关闭，未留「后续另开卡」尾巴 | ✅ | 六张卡全部 CLOSED，对应 PR 全部 MERGED（见 §4）；PR 正文与卡面无「另开卡」遗留，里程碑 #28 下无其它 OPEN 卡（除总索引 #4280 与本卡） |

## 2. 三个大模块拆分结果（对照 `NEW_FILE_LIMITS = 800 行 / max_func 120 / max_cc 20`）

拆分前行数（`d94abe99e^` 即步骤 1 之前）：`daily_scheduler.py` 1661、`summary_service.py` 1496、`penetration.py` 950。

| 包 | 文件数（含 `__init__.py`） | 总行数 | 最长文件 | 最大函数 | 最高圈复杂度 | 超限文件 |
|---|---:|---:|---|---|---|---:|
| `services/scheduler/` | 10 | 2901 | `specs.py` 774 行 | `local_checks.py` 48 行 | 10 | 0 |
| `services/summary/` | 11 | 1861 | `orphan.py` 335 行 | `duplicates.py` / `snapshots.py` 99 行 | 18 | 0 |
| `services/penetration/` | 6 | 1107 | `aggregation.py` 462 行 | `builder.py` 112 行 | 20 | 0 |

指标由 `scripts/guard_service_size.py::collect_metrics` 逐文件实测；三包全部文件均落在 `NEW_FILE_LIMITS` 内。

## 3. 守卫实跑记录（`dev` @ `f364092e1`）

| 命令 | 退出码 | 输出摘要 |
|---|---:|---|
| `python scripts/guard_services_top_level.py` | 0 | `OK: services 顶层零模块（顶层仅 1 个 __init__.py）` |
| `python scripts/guard_layer_direction.py` | 0 | `OK: 分层依赖方向无违规（扫描 1200 个文件，R1~R9 全绿）` |
| `python scripts/guard_service_size.py` | 0 | `OK: … 基线存量：348 个文件 / 87028 行；最长函数 ≤ 165 行 / 最高圈复杂度 ≤ 48；只减不增` |
| `python scripts/guard_rule_registry.py` | 0 | `OK: 87 条判据均已登记且真的在跑；纯文字硬约束 88 ≤ 预算 88。` |
| `python scripts/check_api_conventions.py` | 0 | `OK: API 约定一致（436 条路由…）` |
| `python scripts/check_view_thickness.py` | 0 | `OK: 视图厚度… 22 个文件 / 5536 行 / 37 个 query / 0 个 commit；只减不增` |
| `python scripts/guard_summary_aggregation.py` | 0 | `OK: 资产聚合未分叉（扫描 11 个文件，唯一实现 _per_ledger_buckets 有效）` |

`--report` 为体量基线回写工具（输出完整 `BASELINE` 字典，供冻结基线收紧时粘贴），不是验收判据；本次未改 `BASELINE`（存量 348 文件 / 87028 行保持冻结，只减不增）。

## 4. 步骤卡与 PR 对应（全部 MERGED / CLOSED）

| 步骤卡 | PR | 合并时间（UTC） | 主题 |
|---|---|---|---|
| #4273 | #4283 | 2026-12-31T09:28:54Z | 第 3 批顶层共享件下沉 17 个（顶层 26→9） |
| #4274 | #4287 | 2026-12-31T10:35:07Z | `daily_scheduler` + 巡检三件套 → `services/scheduler/` |
| #4275 | #4294 | 2026-12-31T11:07:39Z | `summary_service` → `services/summary/` |
| #4276 | #4295 | 2026-12-31T11:49:51Z | `penetration` 拆包 + `nav_service` / `trading` 归位 |
| #4277 | #4300 | 2026-12-31T12:11:22Z | `job_base` / `import_records` / `scope` → `services/common/`，顶层清零 |
| #4278 | #4306 | 2026-12-31T13:51:07Z | 分层守卫 R8/R9、`services` 顶层零模块守卫与架构文档固化 |

各卡验收记录可追溯：PR 正文（四问格式 + 命令/退出码/通过数）与提交信息；#4278 另有收口评论。六张卡均未留「另立单跟进」条目。

## 5. 回归网（在 `dev` @ `f364092e1` 实跑）

```text
pytest scripts/tests/test_guard_services_top_level.py \
       scripts/tests/test_guard_service_size.py \
       scripts/tests/test_guard_layer_direction_packages.py \
       backend/tests/core/test_layer_direction.py \
       scripts/tests/test_rule_registry_guard.py -p no:xdist -q
→ 115 passed in 153.97s，rc=0
```

覆盖的变异探针：白名单放宽 / 顶层新增 `.py` / 子目录缺 `__init__.py` / R8 存量增删偏向一侧 / R9 绕过 public 出口、基线陈旧、`--freeze` 重建、输入缺失退出码 2 等。

## 6. 结构现状

- `backend/app/services/`：69 个包 + 顶层仅 `__init__.py`；`*.py` 共 893 个（重构前 867 个）。
- 平台包：`common/`（跨域共享底座）、`adapters/`（外部数据源适配）、`mcp/`（MCP 接入）。
- 编排包：`sync/`（同步编排 + jobs）、`scheduler/`（常驻调度 + 本地巡检）。
- 领域/上下文包：其余 64 个（`fund` / `position` / `pnl` / `ledger` / `watchlist` / `summary` / `penetration` / `nav` / `transaction` / `securities` / `price` …），跨包引用只走 `__init__.py` 重导出（R9）。

## 7. 旧路径 / 旧 import 残留扫描

按 M28 前的 25 个顶层模块名（`async_backfill` / `daily_scheduler` / `summary_service` / `penetration` / `scope` / `job_base` / `import_records` 等）全仓 `git grep`：

- **代码零残留**：`from app.services.<旧模块>` / `services/<旧模块>.py` 在 `backend/app` 与 `frontend/src` 中均无命中（`app.services.penetration` 的命中全部指向**新包** `services/penetration/` 的 public 导出，属合法引用）。
- 允许保留的历史叙述（不影响运行）：`docs/working-notes/**`、`docs/design/**`、`docs/spec/decisions.md`、`docs/spec/tech-debt*`、`docs/spec/data-model.md`、`scripts/guard_service_size.py` 基线历史注释、`services/penetration/__init__.py` 与 `services/summary/__init__.py` 的「原 `xxx.py` 拆分」说明、`scripts/tests/**` 与 `backend/tests/**` 的探针虚构路径。

## 8. 剩余已知例外与理由

| 例外 | 数量 | 理由 / 处置 |
|---|---|---|
| `services.common.*` → 单域服务包存量边 | 20 条（`R8_ALLOWLIST`） | 历史上 `common` 工具直接调用了领域函数；冻结精确对，只减不增，`test_r8_allowlist_matches_real_edges` 钉死与实测相等 |
| 跨包直连内部模块存量 | 822 对（857 条语句、374 个文件，`guard_cross_package_imports.baseline.json`） | 分包前就已存在的跨目录引用；先冻结防增长，再逐步改为走 public 出口；`--freeze` 可重建 |
| 服务体量 / 复杂度存量 | 348 个文件 / 87028 行（`BASELINE`） | 历史文件冻结上限只减不增；新增/改名文件走 `NEW_FILE_LIMITS`（800 / 120 / 20） |
| `services/adapters/` 未改名 `integrations/` | — | 里程碑边界明确不做（另行评估）；不在本次收口范围 |
