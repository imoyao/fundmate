# LOF 溢价套利 / 转托管的账务表达（2026-12-04）

> 状态：**设计，未落代码**。
> 前提已由用户确认（2026-12-04）：场外申购发生在**银河证券自己的场外通道**（券商 APP 直接买），
> 转托管**同一本账**（账本 12「同花顺（银河证券）」，`ledger_type='stock'`）——
> 因此不涉及跨账本迁移，P1 形态就是「一本账里两行持仓互换」。
>
> 触发场景：`大宗商品LOF`（SZ161715）场内 1/29 跳空至 2.8~3.026，同日场外申购确认净值 2.561，
> 系统按「场内撮合价区间」校验净值价 → 400「价格 2.561 超出 2026-01-29 交易日区间」。

## 0. 结论

**三件事，账务上只认两个真实现金点。**

| 动作 | 场所 | 落库 | 现金流 | 盈亏 |
|---|---|---|---|---|
| ① 申购 | 场外（裸码 `161715`） | `buy`，价 = 净值（`price_basis='nav'`） | −998.79 | 0 |
| ② 转托管 | 场外 → 场内 | **同 `link_group_id` 的 `sell` + `buy`，同量同价**（`price_basis='cost'`） | 0 | −转托管费 |
| ③ 卖出 | 场内（`SZ161715`） | `sell`，价 = 撮合价（`price_basis='market'`） | +1014.00 | +15.09 |

三个判断：

1. **venue 是持仓身份，不是交易的附属。** 场外按净值估值、场内按收盘价（`position_price_job._classify:361-380`），
   合成一行会把 18% 溢价算成资产（1/29 虚增 181.35 元），且会写进每日快照与收益日历。
2. **不新增 `txn_type`，也不新增"套利单"实体。** 形态照抄基金转换（`conversion_service.py`）：
   两腿 + `link_group_id` + `import_hash` 后缀 + 幂等预检 + `auto_purchase=False`；
   读侧照抄 `conversion_meta.py`（`display_type` + 腿剔除判据），转换已经趟过一遍。
3. **缺的不是后端能力，是两处入口。** `PositionCreate.venue` 早就有（`schemas.py:41`），
   后端也真按它分流（`position_buy_command.py:230`）；缺的是前端从来不发 `venue`
   （`buyFormPayload.ts` 全文无此字段），以及"转托管"这个动作本身。

## 1. 事实基线（本地库实测，只读）

### 1.1 为什么被拦

| 日期 | 场内 low ~ high | 收盘 |
|---|---|---|
| 2026-01-26 | 2.420 ~ 2.550 | 2.497 |
| 2026-01-27 | 2.470 ~ 2.542 | 2.501 |
| 2026-01-28 | 2.488 ~ 2.751 | 2.751 |
| **2026-01-29** | **2.800 ~ 3.026** | **3.026** |
| 2026-01-30 | 2.723 ~ 2.723 | 2.723 |
| 2026-02-02 | 2.451 ~ 2.451 | 2.451 |

申购确认净值 2.561：低于当日最低价 **9.33%**，低于收盘 **18.16%**。这不是笔误，
这是溢价套利成功的定义——**申购价必然在区间外**。

### 1.2 库里现在是什么状态

| 对象 | 实测 |
|---|---|
| `positions` | **无 161715 行**（买入被 400 挡在门外，一行都没落） |
| `transactions` | 只有 `id=4556`：`sell` / `SZ161715` / 2026-02-25 / 390 份 @2.60 / fee 0.12 / amount 1014.00 / `asset_type='etf'` / `entry_status='orphan'` |
| 账本 | `id=12 同花顺（银河证券）`，`ledger_type='stock'` |
| 161715 净值 | `fund_valuation_daily` **查无任何记录** |

### 1.3 拦截链路（三行代码）

```
domains/positions/views.py:136   validate_trade_price_within_range(data)   # 唯一调用点
services/price/price_range_service.py:180  if resolve_venue(venue, asset_type) != EXCHANGE: return
```

前端只发 `SZ161715` + `type='etf'` → `venue_of_asset_type('etf') = EXCHANGE` → 拿场内高低价校验 2.561。
**这笔交易的真实 {场所, 价格口径} = {OTC, 净值}，两个信号都没传下来。**

## 2. 为什么必须拆成两行持仓

| 判据 | 合并成 `SZ161715` 一行 | 拆成 `161715` + `SZ161715` 两行 |
|---|---|---|
| 场外期间估值 | 按场内收盘价 → 1/29 虚增 **181.35 元（+18.16%）** | 按净值（本地缺净值时停在成本，见 §6 边界） |
| 可卖数量 | 转托管前就显示可卖，与券商实际不符 | 与券商一致 |
| 转托管失败/退回 | 无法表达 | 反向 transfer 即可 |
| 唯一约束 | — | `uq_positions_ledger_symbol_norm (ledger_id, symbol_norm)`：`161715` 与 `SZ161715` 是两个 norm，同账本并存不冲突 |

**被否决的方案**：一次 `buy` 直接记在 `SZ161715` 上（`price_basis='nav'` 放行即可）。
它记账最快、四口径也自洽，但把「场外持有两天」这个事实抹掉了——用户买的是"两天后能卖的份额"，
不是"当天就能卖的场内份额"。**这条作为 P0 的降级路径保留**（见 §7），不作为目标形态。

## 3. 写入链路：改三处，不改枚举

### 3.1 `price_basis`（新字段，缺省 `market`，行为不变）

区间校验唯一的正当职能是**防手误**（2.561 打成 25.61），它只能验「由交易所撮合产生的价格」：

| `price_basis` | 价格来源 | 场景 | 区间校验 | 整手校验 |
|---|---|---|---|---|
| `market`（缺省） | 撮合成交价 | 股票/ETF/LOF/转债的 buy / sell | 验 | 买验、卖按碎股规则 |
| `nav` | 基金净值 | 场外申购、场内 LOF 申购（D139 同口径） | **不验** | **不验**（申购不是申报） |
| `cost` | 成本结转 | 转托管、股份划转（原 `deposit/withdraw` 路径） | **不验** | **不验** |

改法（最小）：

```python
# price_range_service.py:160 附近
_PRICE_BASIS_REQUIRING_RANGE = frozenset({'market'})
def validate_trade_price_within_range(data: dict) -> None:
    if data.get('op_type') not in PRICE_RANGE_OP_TYPES: return
    basis = data.get('price_basis') or _default_basis(data.get('op_type'))  # buy/sell→market, deposit/withdraw→cost
    if basis != 'market': return
    ...  # 其余不变
```

**不能用 `nav_pending` 顶替**：它是"净值还没发布"的语义，会顺手改价、置 `entry_status='pending_nav'`、
把流水交给 `nav_backfill` 回填（`position_buy_command.py:325-345`）。本场景净值是**已知且最终**的，
复用它会制造一条永远等不到回填的 pending 流水。

### 3.2 整手校验：复用既有 `skip_lot_check`，不新增开关

`position_buy_command.py:408` 已有 `if not data.get('skip_lot_check')` 通道，D139 已把它定为
"导入回放恒 True"。转托管转入腿与场内申购同属**非申报**，判据与 D139 完全相同：
`skip_lot_check = (price_basis != 'market')`，由服务层推导，前端不需要知道这个字段。

对照：390 份若按 `etf` 走整手（`trading.py:_get_rule` → 主板 100/100）必被拒；
按 `fund` 走（step 1）能过——这也是§4.3 要求"场外行必须 `type='fund'`"的原因之一。

### 3.3 转托管服务（新文件 `services/venue_transfer_service.py`）

| 项 | 取值 |
|---|---|
| 入参 | `position_id`（转出方）、`to_venue`、`quantity`、`trade_date`（到账日）、`fee`、`idempotency_key` |
| 前置校验 | 持仓存在且属本账本；`to_venue != from_venue`；`0 < quantity <= position.quantity`；**同 `ledger_id`**（P1 硬约束） |
| 身份换算 | `symbol_to = normalize_by_venue(position.symbol, to_venue)`（`symbol_utils.py:336`）；`type` 同步 `fund ↔ etf` |
| 腿 1（转出） | `sell`，`avg_price = position.avg_price`，`fee = 转托管费`，`auto_purchase=False` |
| 腿 2（转入） | `buy`，`avg_price` 同值，`fee = 0`，`skip_lot_check=True`，`price_basis='cost'` |
| 组标记 | 两腿同 `link_group_id`；`extra.transfer = {v:1, role:'out'|'in', direction:'OTC->EXCHANGE', group_no, peer_symbol}` |
| 幂等 | 预检 `import_hash='{key}#transfer-out'`（撞则 409，信封同 conversion）；并发撞唯一约束也收敛为 409 |
| 单事务 | 由请求级 `get_db` 统一提交/回滚（同 `conversion_service`） |

**费用为什么只记转出腿**：`compute_sell_realized_cents` = (价−成本)×量−费（`pnl_service.py:63-77`），
价 = 成本时该腿 realized = **−fee**；转入腿若也记费，成本会被抬高一次、总资产多减一次。
转托管费落在 realized 里，语义正确（它是这次迁移的成本，不是资产）。

### 3.4 读侧：折叠与统计剔除，照抄转换

`conversion_meta.py` 已经解决过同一个问题：落库是 `sell`+`buy`，展示是 `convert`，
统计通过 `non_conversion_leg_condition()` 把腿剔出去（`transaction_service.py:146-157`、
`transaction_summary.py:64-104`）。转托管只需要一份平行的
`transfer_meta` / `transfer_leg_condition`，并在三处序列化（资产流水页 / 账本 Tab / 持仓抽屉）
与汇总里加同一条剔除。

**我上一轮说"这是本方案唯一的技术债"——修正**：这条债转换已经还过一次，有现成范式与现成消费点，
不是新债。真正的新增成本只有「折叠展示」这一处 UI。

## 4. 前端：三个入口

| 入口 | 改动 | 判据 |
|---|---|---|
| 买入表单 | 加「场所」单选（场内/场外，默认按账户类型推断）。选场外 → `symbol` 去前缀 + `type='fund'` + `price_basis='nav'` | 股票账户里能录 390 份 @2.561 场外申购，四口径全对 |
| 手动记账页签 | 股票账户加「转托管」页签：选持仓 → 填份额/到账日/费用 → 提交 | 提交后流水出现一组两腿，OTC 行清零、EX 行 +390 |
| 流水列表 | 同 `link_group_id` 的 transfer 组折成一行「转托管 390 份（场外→场内）」 | 列表 1 行、展开 2 行；汇总笔数不增 |

搜索链路的已知约束（**不阻塞 P1**）：股票账户的搜索只走 `searchSecurities`
（`useSecuritySearch.ts:190-204`），返回的是场内形态。所以"场所"控件的作用是**在搜索命中 LOF 之后
把身份改写成场外形**，而不是让股票账户去搜场外基金——普通场外基金在股票账户里仍然搜不到，
这是另一个问题（见 §6）。

> ⚠️ **实现注记（2026-12-06，PR #3459）**：「改写成场外形」指的是**提交身份**，不是改搜索控件里的
> 那个选项对象。`el-select` 用 `symbol` 当 `value-key` 认选中项，把 `SZ161715` 改成裸码后它匹配不到
> 候选、`currentLabel` 落到不存在的 `value.label` ⇒ 输入框显示为空；而开关自己的显示条件又依赖
> 「带前缀的 symbol」⇒ 点一下自隐、切不回来。正确形态是「搜索原形（带前缀，永不改写）+ 场所」
> 派生出交易身份（`frontend/src/components/QuickEntry/venueOption.ts`），写库仍是裸码 + `fund`
> + `venue=OTC` + `price_basis=nav`。回归网：`e2e/manual-entry.spec.ts` 的「场外申购：不清空证券…」。

## 5. 四口径验算（用真实数字）

| 口径 | 数值 | 依据 |
|---|---|---|
| 账户现金流 | −998.79（1/29）→ +1014.00（2/25），费 0.12 | 转托管两腿同日同额，净 0 |
| L1 净投入 | **998.79**（只有申购那条计） | `cashflow_layers`：L1 只含 `deposit/withdraw`；`buy/sell` 是 L2（`:52-58`） |
| 账户 XIRR | **22.48%** 年化（27 天） | −998.79 @1/29，+1013.88 @2/25 |
| 持仓 XIRR | OTC 腿 −998.79 → 0；EX 腿 998.79 → 1013.88 | 两腿各自自洽 |
| 已实现盈亏 | **(2.60−2.561)×390 − 0.12 = 15.09** | 转出腿价=成本 ⇒ realized = −转托管费（本次 0） |
| 现金残差 | **+15.09** | −998.79+998.79−998.79+1014.00−0.12 |

**为什么不用 `deposit` + `withdraw` 表达转托管**：L1 的定义是"钱跨出本账户集合"，
而 `pair_internal_transfers` 要求配对的两笔分属**不同** `ledger_id`（`cashflow_layers.py:128`）。
同一本账里的存取配不上，只会把 `totals['deposit']` 与 `totals['withdraw']` 各顶高一次；
XIRR 的 `outflow_types` 也会把这笔"没动的钱"当成一次新投入。

## 6. 边界（先说清，再落码）

| 场景 | 本设计下的行为 |
|---|---|
| 部分转托管（只转一半） | 支持，OTC 行保留剩余份额 |
| 转托管失败/退回 | P2：反向 transfer（同组记忆），P1 靠备注 |
| 同一天既有真实卖出又有转托管 | 靠 `link_group_id` 区分，统计按组剔除 |
| 转托管费 | 记转出腿 `fee`；券商实收（常见 0~30 元/笔），以实际为准 |
| 跨账本迁移 | **不做**（本次已确认同一本账）。真要做时 `sell` 在 A 账、`buy` 在 B 账，现金残差各自失真、家庭合计为 0，是另一套口径 |
| OTC LOF 无净值（161715 即如此） | 场外腿定价落 `SKIP_NO_NAV`，`current_price` 停在成本；不阻塞记账，且该计数在同步日志里可见 |
| 股票账户搜不到普通场外基金 | 既有问题，与本设计无关；买入表单的场所控件不解决它 |
| 场内 LOF 手工申购（不转托管，D139 那一类） | P1 后仍被拦（`price_basis` 可由 `venue` 推，但界面没有"场内按净值申购"的入口）；P2 加一个选项即可 |

## 7. 分期

| 期 | 内容 | 判据 |
|---|---|---|
| **P0** | `price_basis` + 整手推导 + `deposit/withdraw` 默认 `cost` | 净值价买入能过；撮合价越界仍拦；划转按成本结转不再被区间挡 |
| **P1** | 买入表单场所单选；`venue_transfer_service` + 转托管页签 + 折叠；读侧剔除判据 | 那笔实盘能一次录完，§5 六个数全对 |
| **P2** | 场内按净值申购、转托管失败退回、跨账本迁移、组级收益汇总 | 按需 |

**P0 与 P1 必须同一次发版**：单独上线 P0 会让场外持仓成为"卖不掉的资产"（没有转托管入口）。
实现上可以拆两个 PR（后端 / 前端），但在 P1 合入前不发起 release PR。

## 8. 判据与反向验证（每条都要能"改回去必红"）

| 编号 | 断言 | 变异探针（删掉实现后必须红） |
|---|---|---|
| A1 | `price_basis='nav'` 时区间校验不执行（2.561 能过） | 删除 `basis != 'market'` 早退 → 用例必须 400 |
| A2 | `price_basis='market'` 时越界仍拦（25.61 被拒） | 整体注释掉校验 → 用例必须绿（证明 A1 不是靠"关掉校验"过） |
| A3 | 场外申购 `symbol` 落成裸码 `161715`、`type='fund'` | 去掉 `normalize_by_venue` → 断言 `SZ161715` 必红 |
| B1 | 两腿 `link_group_id` 相同、金额相等、`quantity` 相等 | 只改一腿金额 → 相等断言必红 |
| B2 | 转托管后 L1 净投入不变（仍 998.79） | 把两腿换成 `withdraw`+`deposit` → L1 断言必红（这是方案选择的核心证据） |
| B3 | 转出腿 `realized = −fee`，转入腿成本 = 原成本 | 给转入腿也加 fee → 成本断言必红 |
| B4 | 390 份不被整手拦（`step=100`） | 去掉 `skip_lot_check` 推导 → 必红 |
| B5 | 同 `idempotency_key` 重提 → 409，且不产生第二组 | 删预检 → 唯一约束冒成 500，必红 |
| C1 | 流水列表 1 行、汇总笔数不增 | 删剔除判据 → 汇总断言必红；删折叠 → 行数断言必红 |

## 9. 不做的事

- **不新增 `txn_type='transfer'`**：新增枚举要同步 8 处白名单，其中 5 处"不报错、只是少算"（`conversion_meta.py` 模块注释的原话）。
- **不建"套利单"实体**：策略不进账务。折价套利、ETF 申赎、跨市场搬砖进来时，不改计算代码——这是"不用每次特殊处理"的判据。
- **不用 `deposit/withdraw` 表达转托管**：L1 会脏（§5）。
- **不动 `PRICE_RANGE_OP_TYPES` 的成员**：改成按 `price_basis` 分流，集合本身保留（它仍是"哪些操作可能带价格"的清单）。

## 10. 待办

1. 落码时在 `docs/spec/decisions.md` 补 **D151**（当前最大 D150，末行 2026-12-03 银行理财）。
2. 新路由需跑 `scripts/check_api_conventions.py --write`；新增服务文件须过 `guard_service_size`；
   表单文件守 400 行（`check_vue_size --threshold 400 --mode fail --baseline`）。
3. 全链路真库验证用 worktree：`PYTHONPATH=<wt>/backend APP_INSTANCE_GUARD=0`，先 `print(app.__file__)` 确认加载的是 worktree。


## 11. 2026-12-23 修订：成组生命周期、跨场所错挂与历史回填

真实数据（160723 / 162719 等 LOF 场外买入 → 场内卖出）暴露出三处缺口，本次一并收口：

### 11.1 删除 / 编辑：两腿同生共死

- **成组删除**：删任一转托管腿 = 同一事务内删除同 `link_group_id` 的全部转托管腿，
  并重算涉及的每个持仓（`services/transfer_group_service.py::delete_transaction_with_group`）。
  删除接口返回 `deleted_count / is_transfer_group / orphan_leg / group_no / affected_position_ids`。
- **孤立残留**：历史数据里只有单腿的（如 160723 的孤立转入 68 份），删除时按「清理残留」
  处理：`orphan_leg=True`，前端确认框与成功提示明确说明，不假装它还能配对。
- **持仓删除连带组**：`DELETE /api/positions/<id>/?delete_transactions=true` 与
  `DELETE /api/ledgers/<lid>/positions/<pid>/?delete_transactions=true` 改走
  `delete_position_transactions`，持仓名下含转托管腿时连带删整组并重算对端持仓。
- **禁止单腿编辑**：`update_ledger_transaction` 入口拦截转托管腿，提示到「交易记录」
  删除整组后重新录入（`transfer_edit_block_message`）。

### 11.2 提交完整性与历史回填

- 幂等预检同时查 `#transfer-out` / `#transfer-in`，历史仅落转入腿的残留也不会放行重提。
- 提交后校验两腿齐全（`_assert_both_legs`），缺任一腿抛错回滚，绝不留半组。
- 目标持仓已清仓且转托管日期 `<= cleared_at` 时走 `backfill_cleared`：
  `reactivate_cleared_position_for_backfill` 把锚点放在本笔前一日，并在落库后按全量流水重算，
  避免历史转入被清仓日锚点排除（162719 形态）。

### 11.3 跨场所同码卖单错挂

- 存量问题：场内卖单（`SZ162719` sell 212）被挂到场外持仓（`162719`），导致场外份额
  卖超触发「卖出比买入多」提示，且转托管表单因持仓已清仓无法选择。
- `dangling_ref_mislink_service` 检出「同代码、不同场所、卖单挂到另一场所持仓」（`cross_venue`）：
  - 无同身份目标持仓时允许按纯卖单重建已清仓的场内持仓；
  - 修复后重算源持仓，并清掉「已清仓 + 手工零锚点」的误清仓锚点（场外买入份额恢复）；
  - 改挂前快照涉及持仓、记录目标上已有流水集合，撤销时可完整还原。

### 11.4 份额巡检提示与前端入口

- 清仓卖超提示缩短为可执行两句话（补记买入 / 删除多记卖出），并追加转托管孤立残留提示。
- 转托管预填遇到待办持仓已不在可选列表时，给出「去补记场外买入 / 去对账中心改挂」按钮，
  不再让用户卡在「必须从持仓选择」的死循环。
- 回归网：`tests/services/test_transfer_group_service.py`（6 例）、
  `tests/services/test_dangling_ref_mislink_service.py`（跨场所 4 例）、
  `tests/services/test_reconciliation_share_integrity.py`（孤立残留提示）、
  `frontend/src/utils/__tests__/transactionDeleteConfirm.spec.ts`。
