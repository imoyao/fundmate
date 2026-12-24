# #4000 后续调查与按需取数修复（2026-12-23）

## 一、积分去向：`economic_query_indicator_series` 不是换源脚本调用的

2026-12-23 20:07:09~20:07:17 的五笔消费（60.84×2 + 121.68×3 = **364.72 积分**）来自
`temperature` 任务（20:04:02~20:08:05），不是 #4000 的 `switch_index_daily_source_to_wind.py`：

- `industry_crowding.py:1031-1064` 在 PB 源不可用时降级到 `_sw_share_records()`，
  该路径 912 行遍历申万 31 个一级行业调 `wind_turnover_rank` → `wind_edb.fetch_edb_series`
  → Wind EDB `economic_query_indicator_series`（精确指标名 `换手率:申万行业指数:<行业名>`）。
- 上游精确名查询仍回同族 10 个指标、约 1200 点 / 52 KB，按返回量计费 60~122 积分/次。
- 近 7 日仅 12-23 出现 `wind_turnover` 日志，4 个 CSV 缓存均建于 12-23 20:07：
  **不是每日触发**，是路径降级 + 本地缓存为空 ⇒ 首次 31 行业全历史拉取的爆发。
- 18:06:54 的 `get_index_kline`（−0.6 积分）才是 `index_daily` job；换源脚本只调该接口。

## 二、缓存与按需取数

| 链路 | 缓存现状 | 结论 |
|---|---|---|
| `wind_macro.fetch_series`（宏观问答） | `macro_cache`：按频率 TTL + 失败回退 stale | 已有成本闸门 |
| `wind_edb.fetch_edb_series`（换手率） | 适配器层无缓存，仅 `wind_turnover` 有 `%TEMP%\fundmate_cache/wind_edb_turnover/<code>.csv` | 实际只有 4/31 行业 |

消费端只有 `wind_turnover_rank` 的 `turnover` + `turnover_rank`（`_MIN_HISTORY=200` 天），
前端 `CrowdingTable.vue` 仅展示分位数字、无 16 年曲线。首次从 2010-06 拉满 31 行业
（约 93 次 / 5600~11300 积分）没有展示价值。

**本次修复**：`wind_edb_budget.initial_begin()` 把首次窗口收敛到最近 400 自然日
（≈250+ 交易日，满足 200 天下限，单次点数远低于 1200 封顶）；之后由 CSV 增量逐日推进，
按每天 100~200 积分可渐进建满 31 行业。同时识别上游「账户积分余额不足 / QPS」报文
进入 6 小时冷却，冷却期内 `wind_turnover_hist` 零上游请求、仍回本地缓存——不改冻结的
`industry_crowding.py`，也不破坏「上游失败回缓存、不抛异常」的契约。

## 三、韭圈儿备份与 1000 重置

备份已找到：`backend/invest.db.backup-indexsrc-20261223-162622`（16:26 SQLite backup API），
含 jiucaishuo **51917 行 / 10 只 `.WI` 全历史**；当前库只剩 2384 行残留
（2025-12-19~12-22，18:06 旧进程回写），与 `wind/raw` 同日重叠 **0 行**。

| 备份 vs 当前 `wind/raw` | 定量差异 |
|---|---|
| 4 只 `anchored`（881001/881003/881007/8841425） | 中位比 1.0000，日收益差 >1pp 仅各 2 天、最大 3.32pp |
| 6 只 `normalized`（8841431/885000/885001/885003/885007/889033） | 2025-09-26 前与万得一致（8841431：523876.6 vs 523876.6759）；2025-09-29 全被重置为 1000.00（万得 530878.50），假跌幅 −57.0%~−99.8%，最大日收益差 −101.15pp；889033 另有 10 倍绝对尺度差 |

重置不是前端画图归一化：`jiucaishuo_adapter.py:195-207` 对无收盘锚的基金指数按
最近窗口收益率 `P(t)=1000×(1+r(t)/100)` 归一化，把**窗口起点**定为 1000。
全量 `date='all'` 起点 2003-12-31；增量 `months=12` 起点变成 2025-09-29，与历史段差 523.9 倍。

**展示层确实有这个问题**：`index_local_daily._read_local` 原先直接读全历史 `close`，
按首尾比价算出 −99.8% 假跌幅。本次改为查询只取 `trade_date / close / source / price_mode`
四列，按 `(source, price_mode)` 与 normalized 基准重置断段，只算最新连续段内的收益。
因此**不需要删那 2384 行残留**（它们与万得零重叠，删了会留一年缺口），
也不需要把 6 只 normalized 全量拉回。

## 四、源归属与后续

`index_daily_job.py:183` 的 `WIND_MCP_INDEX_CODES` 已是常量指派 10 只且 301 行 `continue`
不做运行时回退；18:06 仍写回是因为 16:53 换源提交后后台旧进程未重启。用户重启后待
下一次 `index_daily` 调度验证全部落 `source='wind'`。

后续（需万得积分恢复，另行处理）：用 `get_index_kline`（0.6 积分/次）补万得最近缺口，
并让 `check_index_daily_outliers.py` 按段隔离判据；备份库留作离线审计，不进生产拼接。

## 五、口径修订：清错值而非永久按段隔离（2026-12-23 23:29）

上节「不删残留」是**止血期**判断（避免旧进程回写期留一年缺口），不是最终清理方案。
复核写库逻辑后确认：`index_daily_job._save_data` 是 `(index_code, trade_date)` upsert，
已存在但 `(source, price_mode)` 或 `close` 不同的行**会被覆盖**，不是「有数据就不写」。
因此明天积分恢复后，用万得全量就地覆盖即可清掉 2384 行错值，无需删整段、无需等配额做全量重拉。

### 成本模型（两类接口不能混为一谈）

| 接口 | 调用粒度 | 计费 | 实测 |
|---|---|---|---|
| `index_kline`（`wind_index`） | 一次调用 = **一只指数的一整个日期区间**（≤~7000 行），11 只 = 11 次调用、复用会话 | 按次 | 截图约 0.6 积分/次 ⇒ 11 次全量 ≈ 6.6 积分；瓶颈是 QPS 限流，非积分 |
| `economic_query_indicator_series`（EDB） | 一次一个指标约 1200 点 / 52 KB | **按返回量** | 60.84~121.68 积分/次，5 笔烧 364.72 积分 |

「挨个取历史」不会按行收费；真正需要预算闸门的是按量计费的 EDB 与按次连发的 QPS 节流。

### 落地改动

1. `wind_index_budget.py`：`index_kline` 相邻调用 ≥1.2s 节流；「余额不足」6h 熔断、「QPS」90s 熔断；
   循环下沉为 `run_with_budget`，`wind_index.py` 194/30/5 → 192/27/5（只减不增）。
2. `scripts/repair_index_daily_wind_upsert.py`：默认 dry-run，`--apply` 先 SQLite backup API 备份，
   再单事务 upsert——非 `wind/raw` 的已有行改写成万得真实点位、已是 `wind/raw` 的行不动、
   缺失日期补插；不删任何行、天然幂等（重跑 `updated=0 / inserted=0`），上游失败整批放弃。
3. `check_index_daily_outliers.py`：按 `(source, price_mode)` 分段算单日收益与断档，
   跨源交界单列「源归属切换点」清单（当前真库 96 处）并指向覆盖脚本，不隐藏混源；
   同段内 >30% 跳变仍报异常点，C 类 3 条真实历史仍走白名单。

### 收费账号纪律

- 按量计费接口（EDB）必须窗口封顶 + 缓存 + 额度熔断，绝不首次全历史拉取；
- 按次计费接口（index_kline）默认增量、QPS 节流、额度熔断，全量只由显式脚本触发且默认 dry-run；
- 巡检与展示层都按 `source/price_mode` 分段，禁止跨源拼接；源归属由 `index_daily_job.WIND_MCP_INDEX_CODES` 常量指派，不做运行时回退。

### 明天积分恢复后的收口步骤

```bash
python scripts/repair_index_daily_wind_upsert.py --db backend/invest.db          # dry-run 核对行数
python scripts/repair_index_daily_wind_upsert.py --db backend/invest.db --apply  # 备份 + 幂等覆盖
python scripts/check_index_daily_outliers.py --db backend/invest.db              # 切换点应归零
```

其后 12:00/18:00 的 `index_daily` 调度继续以增量 upsert 保持 `source='wind'`。
