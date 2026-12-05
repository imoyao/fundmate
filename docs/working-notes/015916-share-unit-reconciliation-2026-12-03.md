# 015916（支付宝）份额对不上的定位与方案（2026-12-03）

> 状态：**只诊断，未改数据、未改代码**。按项目纪律，动手前先出文档并确认口径。
> 结论（2026-12-03 用户补充「支付宝实际已清空」后修订）：**两个问题叠在一起**——
> ① 份额单位写错（`14891` 是「份」被当成「最小单位」入库，差约 10000 倍）；
> ② 真实卖出已经发生但**流水里没有卖出腿**。修复目标 = 持仓归零 + 补卖出流水，
> 让流水净额与账上份额同时归零。补卖出前必须先解决①，否则会被数量校验挡住。

## 1. 真库实测（backend/invest.db，只读）

标的：015916 永赢医药创新智选混合C，账本 13 = 支付宝（fund），持仓 `positions.id=44`，`family_id=1`。

| 项 | 实测值 | 换算 |
|---|---|---|
| `positions.quantity` | `14891` | 按库约定 ÷10000 = **1.4891 份** |
| `snapshot_quantity / snapshot_date / anchor_kind` | `NULL / NULL / NULL` | **无快照锚点**，`source='manual'` |
| 流水笔数 / 类型 | 14 笔，`type='buy'` **全部买入** | 卖出 0 笔 |
| `Σ transactions.quantity` | `148,881,500` 最小单位 | = **14,888.15 份** |
| `Σ transactions.amount` | `2,400,002` 分 | = ¥24,000.02 |
| `avg_price` | `16100` | = ¥1.6100（与流水加权吻合） |
| `current_price` | `15304` | = ¥1.5304 |

自洽性反算：`¥24,000.02 ÷ 14,888.15 份 ≈ ¥1.6121/份`，与 `avg_price=1.61` 一致。
若按库里的 `1.4891 份` 计，成本只有 ¥2.40、市值 ¥2.28——与 ¥24,000 的实际投入差一万倍。

**系统自己早就报出来了**：`discrepancies.id=386`

```
domain=B  symbol=015916  ledger_id=13  type=no_anchor  status=pending
expected_value=148881500   actual_value=14891   diff=-148866609
last_run_id=75  first_detected_at=2026-11-15
```

后端出参把它转成「份」（`reconciliation_query.py:124-126`），所以对账工作台看到的是
**理论 14,888.15 份 / 实际 1.4891 份 / 差 −14,886.6609 份**。用户说的「对不上」就是这个数。

另外 `backup_invest_20261202_120529.db` 与 `.backup-tags-offline-2026-12-01/invest.db`
里 44 号持仓同样是 14891（`updated_at=2026-11-28`），说明**不是近期误操作**，是存量老数据。

## 2. 两个问题如何叠加（2026-12-03 修订）

用户补充：**支付宝实际已经清空**，需要补卖出交易记录。这与实测不矛盾，反而解释了 14891 的来源。

1. 买入侧 14 笔合计 `148,881,500` 最小单位 = 14,888.15 份，¥24,000.02；流水无误。
2. 账上 `quantity=14891` ≈ 14,888.15 **份**的整数部分（差 2.85 份），
   说明当初写的是「份」，被当成「最小单位」存了（`Money.SHARE_FACTOR=10000`，`money.py:44`）。
3. 支付宝早已清空（真实持仓 = 0），但卖出腿从未进系统 ⇒ 流水净额停在 +14,888.15，
   账上又因单位错停在 1.4891 ⇒ 两个口径各自都错，2.85 份的尾差来自手工记账取整。
4. 015916 没有导入快照（`position_import_meta` 查无此标的），支付宝买入是手工记账，
   所以「从导入数据看持仓份额」这一侧在这只标的上不存在——**唯一事实源是支付宝账单**。

### 为什么直接补卖出会被挡

`prepare_sell`（`position_sell_command.py:138-142`）校验 `existing.quantity < qty_units`：
当前 `quantity=14891`，若补一笔卖出 14,888.15 份（=148,881,500 最小单位），
必然报「持仓数量不足：当前持有 1.4891」。**这正是用户直觉里"前端会挡住"的那道墙**，
而且它在后端，绕过前端也过不去。

另有一条豁免通道：`is_backfill_of_past`（`state.py:78-107`）——已清仓持仓、流水日 ≤ `cleared_at`
的卖出只落流水不扣份额。但该持仓现在 `ownership_status='active'`、无 `cleared_at`，**当前不命中**。

## 3. 前端/后端确实会挡住卖出——但挡的是错误数据

- 后端 `position_sell_command.py:139-142`：
  `if existing.quantity < qty_units` → 报错「持仓数量不足：当前持有 1.4891，拟操作 …」。
- 前端 `SellForm.vue:55` `:max="maxQuantity"`，`SellQuantityField.vue` 同样按 1.4891 限流。
- `fund_service.py:539-567` 的赎回费计算也用 `total_hold = 1.4891 份`，超出即抛「持仓份额不足」。

所以「前端把它挡住了」的直觉是对的；但根因是**持仓值本身错了**，不是限制逻辑错了。

## 4. 更危险的一处：工作台当前会诱导「以此为准」

`discAction.ts:48`：`no_anchor` 一律给「以此为准」（写人工锚点）。
`hasUnanchoredRecomputeChoice()`（`discAction.ts:63-68`）只在 `actual > 2 × expected` 时才额外给
「按流水重算份额」——015916 是 `actual(1.4891) ≪ expected(14888.15)`，**不满足**这个条件，
所以用户**看不到重算入口**，只能点「以此为准」。

而 `reconciliation_anchor.py:95-100` 的防线只拦 `flow_disproves_position`（净额 ≤ 0 且账上有份额）。
015916 净额 = +14,888.15 > 0，守卫放行 → `write_anchor_from_position` 会把 **1.4891 份写成人工锚点**
（`reconciliation_anchor.py:106-110`）。一旦写下去：
- 错误值被固化成基准，`anchor_kind=manual` 还会挡住后续同日外部快照覆盖；
- 以后再跑对账反而「平了」，真正的问题被埋掉。

**因此：处理 015916 前不要点「以此为准」。**（同类 #399 的 118001 也是这个形态，账上 2436 份 / 流水 0.27 份，
那条因为 `actual > 2×expected` 才会显示重算入口；015916 是反向失衡，恰好漏掉。）

## 5. 关于「显示两个字段」的裁决

用户的诉求「两个数据都记录和展示」——**展示要补，存储不要再加字段**：

| 口径 | 现有承载 | 是否再存一份 |
|---|---|---|
| 账上份额（账单为准） | `positions.quantity`（D80 唯一事实源） | 否 |
| 导入快照份额 | `positions.snapshot_quantity + snapshot_date + anchor_kind` | 已有，仅导入持仓有；015916 无 |
| 流水推算份额 | `compute_anchored_state()` / `theoretical_qty()` 实时派生 | **否**：派生值一存就会过期，制造第二套真相 |

所以：
- **不能**新增一列「流水推算份额」去和 `quantity` 并列存储。D80 已定「份额唯一事实源 = positions.quantity」，
  再加一个存储值就是新的不一致来源。
- **应该**在两个界面把两个数并排、带单位和来源标出来：
  1. 对账工作台已有「理论持仓 / 实际持仓」两列（`DomainBDiscTable.vue:39,48`），但列名没点明「流水推算 / 账上」，
     建议改成带口径的标签（如「流水推算份额」「账上份额（账单）」），并在异常时给出「约 10000 倍 → 疑似单位错」的提示；
  2. 持仓详情页目前只显示账上份额，建议加一行「按流水推算」对照，无流水时显示「—」，与 D81 的空值语义一致。

## 6. 建议的执行顺序（修订：支付宝已清空 → 补卖出）

### 第一步：先把份额单位修正到「可卖出的正确基线」

目标：让 `positions.quantity` 反映**卖出前**的真实份额，这样卖出校验才放行。
先备份 `backend/invest.db`（项目纪律：不可逆写库前备份）。

- 走现有「按流水重算份额」动作，结果 `quantity = 148,881,500` 最小单位（14,888.15 份），
  `avg_price` 按移动加权重算（`position_recompute.py:82` → `compute_anchored_state` → `derive_state_from_txns`）。
  净额 > 0，不触发 D117 的清仓闸门。
- 若坚持用账单整数 14,891 份，则直接把 `quantity` 改为 `148,910,000`、`avg_price` 保持 `16100`；
  2.85 份尾差另案核对。**推荐前者**：重算后份额与流水严格自洽，补卖出时能一次扣平到 0。

⚠️ 仍然不要点「以此为准」——它会把错误的 1.4891 固化成锚点。

### 第二步：补卖出流水（让账实一起归零）

用正常「记一笔卖出」入口（不是对账补录），按下表填入。**卖出数据必须由用户提供/核对支付宝记录**：

| 字段 | 取值 | 备注 |
|---|---|---|
| 持仓 / 标的 | position 44 / 015916 | 支付宝账本 13 |
| 卖出份额 | 14,888.15 份（或账单实际清算份额） | 走完第一步后 `maxQuantity` 应已放到这里 |
| 卖出日期 `trade_date` / `confirm_date` | **用户填** | 基金按确认日结算；用真实赎回确认日 |
| 卖出价格 `avg_price` | **用户填** | 当日基金净值（元/份），不是成本价 |
| 手续费 `fee` | **用户填** | 支付宝卖出费（一般 C 类持有够久为 0） |
| `amount` | 系统按 `price × qty` 自动算 | `write_sell_transaction:254` |

写出来后系统自动完成三件事：
- `apply_sell_to_position:206-211` 扣份额到 0 → `mark_position_cleared`（`cleared_at` 取确认日），**行保留不删**；
- `prepare_sell` 用扣减前均价算 `realized_pnl`（`pnl_service.py:63`，`(成交价−成本均价)×份额−费`）落进流水；
- `write_sell_transaction:236` 落卖出流水，回款自动申购货币基金（如账本配置启用）。

结果：持仓 `quantity=0`、`ownership_status='cleared'`，流水净额 = 0，与支付宝账单一致。

> 若卖出发生得很早、且用户希望「只补流水不动份额」，可先把持仓设为 `cleared` +
> `cleared_at = 卖出日`，再补卖出流水（日期 ≤ `cleared_at`）→ 命中 `is_backfill_of_past`
> 豁免、只落流水不扣份额。但这条路**要求先有准确的 cleared_at**，且绕过了 realized_pnl 的自动结转，
> 只在用户能给出确切清仓日时才考虑；常规补录走上面那张表更稳。

### 第三步：代码守卫（另开 worktree / PR）

1. **单位异常识别**：`no_anchor` 且 `expected > 0` 时，若 `expected / actual` 落在 `10^3 ~ 10^5`
   （或反向），判为疑似单位错——禁用「以此为准」，文案改为「先核对份额单位」。
   判据落在 `reconciliation_theory.py` 的单一出口，检测与动作共用（沿用 #3125 的单源纪律）。
2. **补上反向失衡的重算入口**：`hasUnanchoredRecomputeChoice` 从
   `|actual − expected| > expected` 改为覆盖 `actual < expected / 2` 的情形；
   仍只是「可选动作」，不自动改数。补 `discAction.spec.ts` 反向用例。
3. **卖出前提示**：`SellForm` 在 `maxQuantity` 与流水推算值差一个量级时给警示，
   而不是只把输入框 `max` 卡死。
4. **出自 `guard_user_facing_copy.py` 口径**：提示只说用户该做什么，不出现接口路径、HTTP 方法。

### 第三步：展示（可与第二步同 PR）

- `DomainBDiscTable.vue` 表头改为带口径的双标签；
- 持仓详情加「流水推算份额」对照行；
- 上述两个展示都复用 `Money.min_unit_to_shares`，不另写换算。

## 7. 验证判据

- 第一步后：`positions.id=44` 的 `quantity = 148,881,500`（14,888.15 份），
  `compute_anchored_state` 与账上一致；卖出页 `maxQuantity ≈ 14888.15`，不再报「当前持有 1.4891」；
- 第二步后：44 号持仓 `quantity = 0`、`ownership_status='cleared'`、`cleared_at = 卖出确认日`；
  流水 14 买 + 1 卖，`Σ net_quantity = 0`，卖出流水 `realized_pnl` 非 NULL；
- 域 B 重跑后 `discrepancies#386` 不再 pending；`cleared_positions` 生成一条 015916 周期记录；
- 单位异常守卫的变异测试：把 `expected/actual` 判据摘掉 → 对 015916 形态必须转红；
- `hasUnanchoredRecomputeChoice` 反向用例：`expected=14888.15, actual=1.4891` 必须返回 true。

## 8. 回滚

- 数据修复：改前把原值 `14891` 与 44 号持仓整行导出存档；出问题用备份库覆盖（写库前已备份）。
- 补卖出流水：记录新流水 id，出问题删该流水（删除会自动重算份额，`recompute_from_transactions`），
  再把持仓状态恢复为修正后的份额；
- 代码改动：单个 PR revert 即可，无数据迁移。

## 9. 已知边界

- 全库还有 118001（持仓 1044，账上 2676 / 流水 24,362,676）等同类单位失衡形态；本文件只处理 015916，
  其余应另开卡按同一判据扫描后批量确认。
- `position_share_audit.py`（#3135）只盯「净额 ≤ 0 仍挂着份额」，对 015916 这种「净额远大于账上」不命中，
  属覆盖盲区，第二步的守卫正是补它。
