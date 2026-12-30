# 份额精度分层与对账尾差处理（2026-12-24，源 CNB #1967）

> 状态：**分析 + 只读统计脚本，未改任何业务代码与数据**。
> 相关：`backend/scripts/audit_share_tail_diff.py`（本卡新增的只读统计）、
> `backend/tests/scripts/test_audit_share_tail_diff.py`（21 条回归网）。
> 结论一句话：**精度不能往下降，要改的是「对账判据」——把「可解释尾差」与「真差异」分开。**

## 1. 用户问的是什么

两张卡的问题叠在一句话里，先拆开：

1. **对账中心刷屏**：老提示「份额对不上」，每次都差零点零几分 / 零点零零几分，
   要人工去处理；
2. **精度该定多大**：现在记账是份额 2 位（平台确认口径）、系统算的是 4 位；
   放太大怕误差累积，放太小又要频繁处理 3 位以下的尾差。想知道成熟软件怎么处理。

## 2. 现状核查（本仓代码实证，2026-12-24）

### 2.1 精度本身是对的，不要动

| 口径 | 存储 | 位置 |
|---|---|---|
| 金额 | 整数「分」×100 | `backend/app/core/money.py@origin/dev:41` `CENT_FACTOR` |
| **份额** | **整数最小单位 ×10000（4 位小数）** | `money.py@origin/dev:44` `SHARE_FACTOR` |
| 价格 | 0.0001 元 ×10000 | `money.py@origin/dev:47` `PRICE_FACTOR` |
| 净值 | DECIMAL 直存 | `docs/spec/conventions.md` §2.11 |

这是**冻结契约**（`conventions.md` §2.11「金融数据精度强制规范」）。
把份额降到 2 位等于每次舍入丢 0.005 份，几百笔流水后持仓份额会系统性漂移——
用户担心的「记账误差」正是这条路。**所以 4 位不能降，真问题不在精度。**

### 2.2 对账判据是 `diff != 0`，最小单位也算差异（刷屏的真身）

- `backend/app/services/reconciliation/reconciliation_service.py@origin/dev:114`（域 B）
  `diff = pos.quantity - theoretical_qty` → `if diff != 0:` 就建 `quantity` 差异卡；
- `backend/app/services/reconciliation/reconciliation_consistency.py@origin/dev:142`（快照一致性巡检）同款。

份额是整数最小单位（0.0001 份），**只要有 1 个最小单位尾差就必进待办队列**，
并且每轮对账都会重建同一张卡（upsert 同业务键）——这就是「老在提示」。
「差 0.0004 份」和「少记了一笔买入」在当前模型里长得一模一样
（`discrepancies.discrepancy_type` 只有 `quantity | cost | cash | orphan | no_anchor`，
`backend/app/domains/reconciliation/models.py@origin/dev:28`）。

### 2.3 舍入规则自己不统一（尾差有一半是被我们造出来的）

- 全仓 `quantize()` **28 处没写 `rounding=`**（实测口径：`grep -rn "quantize(" backend/app | grep -v rounding=`），
  走 Decimal 默认 **ROUND_HALF_EVEN（银行家舍入）**；而 `Money` 一律 `ROUND_HALF_UP`。
  典型：`backend/app/services/importer/connector_flow.py@origin/dev:169`
  `qty = (amount / nav).quantize(Decimal('0.01'))` —— 既是 **2 位**（份额被截成平台口径）、
  又是银行家舍入。1.005 会舍成 1.00，平台给 1.01，**一笔就差 0.01 份**。
- 两处反推份额是 `round(x, 4)`（`fund_nav_resolve.py@origin/dev:534`、
  `sync/jobs/nav_backfill_job.py@origin/dev:166`）——4 位对 2 位，天生对不齐。
- 已存在的 5 处容差各写各的、互不引用：
  `mcp/sync_flow.py@origin/dev:106` `QUANTITY_TOLERANCE=0.01`；
  `position_share_audit.py@origin/dev:103` `CLEARED_OVERSOLD_TOL_UNITS=100`（0.01 份）；
  `position_sell_oversell.py@origin/dev:89` `DUST_RATIO_DENOM=200`（0.5%）；
  `importer/value_consistency.py@origin/dev:56-58` `NAV_QUOTE_STEP / SHARE_QUOTE_STEP`；
  `importer/nav_fill.py@origin/dev:57-58` `SHARE_QUANT=0.0000`。

**五处容差、五种来源、没有一处说得清「为什么是这个数」**——这正是「尾差总要人工处理」的土壤。

## 3. 成熟系统怎么处理这类问题

不是「有一个正确的小数位数」，而是**三层各管一件事**（也是行业里 TA / 托管 / 记账系统的通行做法）：

| 层 | 用什么精度 | 干什么 | 谁说了算 |
|---|---|---|---|
| **平台确认层** | 场外份额 2 位、场内整数份、净值 4 位 | 这就是「事实」，账单/交割单写多少就是多少 | 基金合同 / TA |
| **系统内账层** | 4 位（本仓已有） | 成本、收益、XIRR、聚合统计要自洽，不因舍入丢数 | 自己 |
| **对账层** | **按平台规则反推「可解释上限」** | 差额落在上限内 → 归为尾差；超过 → 才是真异常 | 由舍入规则推导 |

关键点（本仓能直接用的三条）：

1. **尾差有理论上限，不是拍脑袋的常数**：场外每笔最多差 0.005 份（四舍五入到 2 位）；
   N 笔参与轧差的流水最多差 `0.005 × N` 份。1 笔时 0.005，20 笔时 0.1——
   **所以固定 0.01 在大笔数下不够用，还说不出道理**。
2. **场内是整数份**（截位到整份，余款退回），单笔上限 0.5 份，且**不随笔数累积**
   （误差在买入端一次性结清）。按 `core/venues.py` 的 `venue`（EXCHANGE / OTC）就能分叉，
   **不需要新加字段**。
3. **尾差要显性化，不是静默丢掉**：行业做法是设「尾差归集项」——差额记进一个
   可查、可累计、可解释的科目，而不是让它在待办里和真错混在一起。
   本仓没有科目体系（也不该造），对应物是：**差异行上的「容差内 / 超容差」标记**，
   以及对账摘要里单独一个计数。

## 4. 建议怎么做（三档，A 建议先做）

### A 档（最小、立刻能降噪）

1. **统一舍入**：`quantize()` 缺 `rounding=` 的 28 处全部显式补 `ROUND_HALF_UP`
   （与 `Money` 同口径，与平台「四舍五入」一致）；`connector_flow.py:169` 那份
   份额同时改到 4 位（它现在写 2 位，是把平台确认值当成了记账值）。
2. **单一判据** `share_rounding_tolerance(n_flows, venue, position)` 落在
   `backend/app/services/reconciliation/reconciliation_theory.py`（与 `theoretical_qty` 同源，不另起一份）：
   - OTC：`50 × max(n_flows, 1)` 最小单位（0.005 份 × 笔数）；
   - EXCHANGE：`5000` 最小单位（0.5 份）；
   - 有锚点：只数**快照日之后**的份额级流水（口径同 `theoretical_qty`）；
   - 判不出 venue：返回 `None`，**不猜**（保持现状报差异）。
3. `reconciliation_service.py:114` 与 `reconciliation_consistency.py:142` 改用该判据：
   **`abs(diff) <= tol` 不建卡**（也不改数据、不写锚点）。

### B 档（要「尾差可见」才做）

- `discrepancies` 挂一个 `tolerance_units`（或加 `rounding` 类型），
  「已核对」段里列数、不进待办队列；前端 `frontend/src/constants/index.ts@origin/dev:222`
  `DISCREPANCY_TYPE_LABELS` 同批补中文标签。这需要一次迁移 + 前端改标签。

### C 档（明确不做）

- ❌ 「份额尾差过渡科目 / 定期核销」：本仓没有会计科目体系，也没有总账子账；
  **份额的真相是账单不是流水**（`reconciliation_recompute.py` 已定调）。
  要「核销」就得改持仓份额，那是把可解释尾差洗成真改数。
- ❌ 新增「确认舍入规则」字段：`venue`（EXCHANGE / OTC）已经能派生出场内/场外。
- ❌ 把份额精度降到 2 位：等于把系统误差固化进账，D80 之后「份额唯一事实源 =
  `positions.quantity`」会被污染。

## 5. 先跑一遍真库再决策（本轮已备好脚本）

本卡新增 **只读** 统计脚本（`mode=ro`，不写库、不开写事务、不改任何差异行）：

```bash
cd backend
python scripts/audit_share_tail_diff.py --db invest.db
python scripts/audit_share_tail_diff.py --db invest.db --json-out tail_diff.json
```

它回答一个问题：**当前 pending 的 `quantity` 差异里，有多少张 `abs(diff)` 落在
`0.005 × 笔数`（场外）/ `0.5 份`（场内）之内**。

- 若这个数可观（比如过半）⇒ A 档立刻开工，收益直接；
- 若这个数是 0 ⇒ 尾差不是主因，回头看 `no_anchor` 缺基准那批、或 #3441 的
  已清仓超卖那批（`sync_logs` 里的 `share_integrity_guard`）。

判据边界（**别读成「within 就不用管」**）：`within` 只说明差额可被平台舍入解释，
不代表数据一定对——真库里既有 0.0004 份的真尾差，也有存量坏数据（单位写错差一万倍，
见 `015916-share-unit-reconciliation-2026-12-03.md`）。**`beyond` 才是必须排查的**，
`unknown` 是判不出场所、不下结论。

## 6. 还有两处「对账提示」与精度无关，别混在一起

用户说的「比如分红有问题之类的」——分红类的提示有两条独立通道，它们**不是**尾差：

- 红利税待核对：`backend/app/services/dividend/dividend_tax_scan.py@origin/dev:452`
  `scan_dividend_tax`（待办 `STATUS_PENDING='待核对'` / `已记-比例异常`）；
- 分红记账证据缺口：`backend/app/services/dividend/dividend_evidence_audit.py@origin/dev:98`
  `scan_dividend_evidence_gaps`（无买入流水 / 分红早于建仓）。

它们的判据与份额精度无关；分红**金额**是整数「分」，分红**份额**是 4 位最小单位，
不受本次尾差口径影响。若这几条也在刷屏，得单独看（「分红早于建仓」是 12-18 新上的
判据，命中的是老错账）。

## 7. 要 owner 拍板的三条（口径类，AI 不自行定）

1. **容差用公式还是固定值？** 建议公式（`0.005 份 × 笔数`，有推导、随笔数自适应）；
   固定 0.01 便宜但说不清，且 20 笔时不够。
2. **场内份额要不要单独按整数份口径判？** 建议按 `venue=EXCHANGE` 分叉（上限 0.5 份），
   但场内 LOF 有场外申赎转换，需要确认是否接受。
3. **尾差进不进 `discrepancies` 表？** 进（新增 `tolerance_units` / `rounding` 类型，可查可忽视）
   还是不进（只在巡检里静默放过）——决定要不要迁移 + 前端改标签。

## 8. 验收（若 A 档开工）

- `python -m pytest tests/scripts/test_audit_share_tail_diff.py -q`（本轮新增，21 passed）；
- 新增判据 `share_rounding_tolerance` 的单测：OTC 1 笔 / 20 笔、EXCHANGE、有锚点只数锚点后流水、
  venue 判不出返回 None；
- 真库只读：`audit_share_tail_diff.py` 跑出 before/after 分布（A 档上线后 `quantity` 差异
  数应**只降不增**，且 `beyond` 那批一条不少）；
- 全量 `pytest -p no:xdist -m "not slow"` 通过（现有 `test_reconciliation.py` 不得回归）。
