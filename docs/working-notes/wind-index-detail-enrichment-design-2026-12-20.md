# 万得系指数详情页数据填充方案（2026-12-20）

> 状态：设计定稿，按本文实现。问题起点：万得系指数详情页只有名称和编码，
> 8 个事实格里除「发布机构」外全是「—」，简介整段隐藏，用户判断页面无价值。

## 0. 一句话结论

万得 MCP **已接入且已配 Token**，缺的不是连接，而是**三条落库/读路径的接线**：
档案（发布机构全称/基期/基点/成份数）有现成工具却无消费方；估值工具可用但
万得码不在目标池；阶段收益的数据（点位）每天在落库却没被详情页读。

## 1. 实证事实（先证据后方案，全部 2026-12-20 本机真机采样）

| 事实 | 证据 |
|---|---|
| 万得名录是静态 `(code, name)`，无资料字段 | `index_catalog_job.py:38-57,95` 写入只有 code/name/exchange/source/publisher |
| 页面 8 格的取数源 | `index_profile.py:130-146`：名称/发布机构←catalog；发布日期/样本数/加权方式/币种/简介←中证官网 `index-basic-info`（不收录万得自有指数，全空）；PE/股息率/分位←`latest_index_valuation` |
| `get_index_basicinfo` 认万得**名称**，可取档案 | 真机采样「万得全A」→ `881001.WI / 发布机构=万得信息技术股份有限公司 / 基点=1000 / 成份个数=5580`；「万得偏股混合型基金指数」→ `885001.WI / 基期=2003-12-31 / 基点=1000 / 成份个数=5537` |
| 采样返回**按问句重排**，问一个可能回多个 | 同问句回 885073 + 885001 两行 ⇒ 必须按 Wind 代码精确匹配，不能取首行 |
| `get_index_fundamentals` 对万得码可取估值 | 真机采样「万得全A」→ `881001.WI / PE=19.6668 / PB=1.6174 / 股息率=2.0801 / PE分位=36.3636 / 2026-12-18` |
| 估值目标池不含万得码 | `index_valuation_pool.py:47-49` 核心池只有 931151；温度计 `wind_valuation.py:40-47` 宽基固定 6 只 |
| 点位每天在落库但收益不读它 | `index_daily_job.py:54-74` 抓 18 个万得码；`index_metrics.py:102-116` 收益只走中证官网/腾讯直连（万得码两路都不覆盖） |
| 两个 Wind 域 token 同源 | `credentials.py:41-46`：`wind` / `wind_index` 都读 `WIND_MCP_TOKEN`；本机 `.env` 已配 |
| 读路径已有 Wind 估值回落 | `index_valuation_lookup.py:97-127` `latest_wind_valuation` 读 `market_multi_items`（source=`wind_valuation`），只因池里无万得码而空 |

## 2. 三路改造（全部复用既有基建，零新表 / 零迁移）

### 路 A：档案填充（新增）

- **取数**：新增 adapter `services/adapters/wind_index_profile.py`，封装聚合网关域
  `index_basicinfo`（`get_index_basicinfo`）。按名称查询、**按 Wind 代码精确匹配**对应行
  （采样证明按问句重排，取首行会串指数）。列随问句变化 → 按谓词认列（复用
  `WindProvider.extract` 的行字典），缺失列补 None。
- **落库**：新增 job `services/sync/jobs/index_wind_profile_job.py`，复用 `market_multi_items`
  （`source='wind_index_profile'`、`item_type='index'`、`item_code=裸码`、
  `data={publisher_full_name, base_date, base_point, constituent_count}`），
  按 (source, item_type, item_code, 当日) 覆盖式 upsert，沿用温度计「按 source 删当天重插」语义。
- **读路径**：`index_valuation_lookup.py` 新增 `latest_wind_profile(db, code)` 读上述行；
  `latest_index_valuation` 在官方估值整块缺失时把档案字段并入返回值
  （`publish_date` / `cons_number` / `publisher_full_name`），**不碰冻结的 `index_profile.py`**。
- **调度**：登记 `index_wind_profile` 进 `_JOB_TEMPLATES` + `.env.example` + `_NOT_SCHEDULED`
  移除（守卫 `guard_scheduler_env_example` / `guard_job_schedule_coverage` 约束），
  每日 20:30（温度计之后）。

### 路 B：估值填充（配置，零新代码）

- 把 `WIND_INDEX_CATALOG_PAIRS` 的 18 个万得码 + 名称登记进
  `index_valuation_pool.py::THEME_INDEX_CORE_POOL`（只登记已采样过的码；
  18 个中未逐个采样的先按 best-effort 登记，取不到由适配器降级、详情页「—」）。
- 效果：每日 `TemperatureJob` 自动取这 18 只的 PE/PB/股息率/分位落入
  `market_multi_items`，`latest_wind_valuation` 立刻读到，详情页三格有值。
- 成本：18 只分 2 块（CHUNK_SIZE=10），约 +4~8s，可控。

### 路 C：阶段收益填充（复用本地点位）

- `index_metrics.py` 的 `_fetch_daily_series` 增加一路：万得码（`.WI` 裸码或 8 开头）
  在中证/腾讯都空时，回退读本地 `index_daily`（`source='jiucaishuo'` / `wind`，
  该表每天 18:00 已抓 18 个万得码），按 `index_code` 精确匹配 `.WI` 形态。
- 该模块冻结在 426 行 / max_func 82 / max_cc 15，改动需按守卫 `--report` 实测：
  若涨基线则不内联——把「读本地点位」下沉到新模块，主函数只留一次调用（净减）。
- 口径标注：本地点位是 `anchored`/`normalized`（派生）或 `raw`（真实），
  收益是价格口径，脚注沿用既有 `source`（新增 `index_daily` 值）。

## 3. 明确不做（避免范围失控）

- **不做 ETF scale 接万得**：ETF 规模走本地 `etf_scale_fee.py`（交易所份额×净值 + 腾讯兜底），
  万得基金域只有 `fund_info`/`fund_holdings`，无 ETF 规模工具；`sfg_*` 是见基行事 MCP，非万得。
- **不碰 ETF 对比表**：它的覆盖率由 `channel_links` 决定（约 66%），与本次万得档案无关。
- **不改中证/国证的既有链路**：只对万得码增加回退，不影响其他品类。
- **不新建表 / 不写迁移**：全部复用 `market_multi_items` 既有 JSON `data` 列。

## 4. 风险与回退

| 风险 | 处置 |
|---|---|
| 上游按问句重排导致串指数 | adapter 按 Wind 代码精确匹配；匹配不到 → 该行 None，不写脏数据 |
| 「加权」问法放大百倍（估值已知坑） | 复用 `wind_index_valuation` 的问句（不含「加权」+ 区间校验），不新写 |
| Token 未配 / 额度用尽 | 各 job 按平台隔离成 `degraded`（不进 errors），详情页继续降级「—」，不误报「无数据」 |
| 冻结文件涨基线 | 下沉到新模块，主函数净减；改完必跑 `guard_service_size.py --report` |
| 名录重建抹掉数据 | 档案存独立 source 的 `market_multi_items`，与 `index_catalog` 覆盖式重建解耦 |

## 5. 验收判据（可机器化）

1. 档案 adapter：真机采样两行不同指数不串码；问句重排时按代码精确命中（变异测试：取首行必须红）。
2. 估值池：18 个万得码登记后，`resolve_index_valuation_targets(None, base)` 返回值包含它们（单测）。
3. 详情页：`build_index_profile` 对 881001 返回的 `publish_date` / `cons_number` / `pe` 非 None（用真机落库后的本地库查）。
4. 收益：`build_index_returns` 对 881001 的 `returns.y1` 非 None（本地 `index_daily` 有序列）。
5. 调度：新 job 在 `_JOB_TEMPLATES` / `.env.example` / `_NOT_SCHEDULED` 三处一致，守卫绿。
6. 门禁：`ruff check` + `ruff format --check` + 相关 pytest + 体量守卫全绿；变异验证过。
