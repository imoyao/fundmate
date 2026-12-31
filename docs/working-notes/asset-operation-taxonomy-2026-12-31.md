# 资产操作类型注册表与流水映射整理（2026-12-31）

> 状态：设计定稿，分期实施（TODO 见文末）。目标是把「同一套操作类型」从当前 5 处各写一份，
> 收敛成**后端单一注册表**，导入识别、落库执行、手动记账、前端展示共用同一份声明。
> 相关：#3607（转股账面价值结转）、#3644（转股候选确认）、#3608（零张旧种子重复）、
> #4281（转股腿按份额判重）、#2836（兑息/税配对）、#2832（兑付命令）。

## 1. 当前痛点

同一份「操作类型」散落在 5 处，每加一种业务都要逐处打补丁：

| 位置 | 现状 |
|---|---|
| `backend/app/services/importer/mappings.py` | `BusinessType` 11 个通用码 + `THS_OP_MAP` / `FUND_OP_MAP` / `STOCK_OP_MAP` / 各平台别名 |
| `backend/app/core/constants.py` | `THS_OP_TYPE_MAP` 又一份中文映射（两表曾漂移，见注释） |
| `frontend/.../manual/manualView/manualEntryModel.ts` | 手动记账按 `ledger_type` 硬编码 `StockOpType` / `FundOpType`，没有按资产类别分 |
| `services/bond/bond_conversion_*` / `reconciliation/bond_conversion_views.py` | 转股是「导入成 withdraw+deposit 两腿 → 工作台候选 → 人工确认」；没有导入期识别、没有手动入口 |
| `services/position/position_bond_command.py` | `bond_redeem` 是单独提交通道；强赎/回售/到期混成一个码，无子类型 |

后果：功能靠补丁往前挪；排查时不知道某行是自动识别的、导入映射的、还是人工录的；
同一业务在不同入口的口径容易再次分叉。

## 2. 统一模型

### 2.1 操作注册表（单一真相源）

后端新增 `app/core/asset_operations.py`（或 `services/operations/registry.py`），按**资产类别**声明操作：

```text
OperationSpec
  code                canonical 操作码（如 bond_convert / bond_redeem）
  asset_classes       适用资产类别（bond / stock / fund / cash / money_fund / reverse_repo / ...）
  label / group       中文名；primary（高频）/ secondary（低频）/ event（非流水事件）
  manual              是否可在完整记账页手动录入（表单 id / 输入字段）
  inputs              字段声明：数量、价格、金额、费用、目标标的、日期、子类型...
  derives             推导式：数量=金额÷价格、股数=张数×100÷转股价、兑付净额回退顺序...
  emits              产出的流水行：txn_type + extra 语义 + 是否成组
  effects             持仓/成本/已实现盈亏策略（如 bond_convert=账面价值结转）
  aliases             各导入源的原始操作名别名（同花顺/天天基金/MCP/标准模板/AI）
  detect              自动识别判据（规则 id + 置信度档 + 降级策略）
  invariants          落库前硬校验（份额>0、面值守恒、兑付金额口径等）
```

**前端不另建操作表**：`GET /api/meta/asset-operations/` 下发（或由后端生成 TS 常量），
手动记账按所选资产类别取 `manual=true` 的项渲染；导入器按 `aliases` / `detect` 映射到同一个 `code`。
导入与手动最终都调用同一个**操作执行器**（每个特殊操作只允许一个执行器）。

### 2.2 流水操作标注（后台可查、可回滚）

给 `transactions` 增加可空列（SQLite ADD COLUMN 成本低；结构化字段可筛选，比塞 `notes`/纯 JSON 好查）：

| 字段 | 值域 | 说明 |
|---|---|---|
| `operation_code` | `bond_convert` / `bond_redeem` / `bond_interest` / `buy` / `sell` ... | canonical 操作码（与注册表同源） |
| `operation_origin` | `manual` / `import` / `auto_detect` | 这条怎么来的 |
| `operation_status` | `auto_applied` / `confirmed` / `pending_review` / `rejected` / `reversed` | 自动高置信入账 / 人工确认 / 待核对（未入账） / 判不是 / 已撤销 |
| `operation_rule` | 如 `bond_convert.pair_face_v1` | 命中的识别判据 id |
| `operation_evidence` | JSON | 当时依据：原始 opName、两腿 id、面值差、转股价、条款日期、上游原文 |

约定：

- 多腿操作（转股/兑付/转换/转托管）两腿共用 `link_group_id`，并写同一组标注字段；
- 自动落库同时写 `adjustment_logs`（可撤销、含 before/after），候选/忽略复用 `bond_conversion_ignores`
  与对账工作台（`pending_review` 可重新扫描、可人工确认/拒绝）；
- **低置信永不自动入账**：只落候选/待核对；自动入账必须带 `operation_rule` + `operation_evidence`；
- 提供只读排查入口（CLI/接口）：按 `operation_origin` / `operation_status` / `operation_rule` /
  账本/日期筛选，打印 evidence；重跑识别器带 `--explain` 输出命中/未命中的具体差值；
- 普通 buy/sell 也写最小标注（`operation_code`, `origin=manual|import`），口径统一。

## 3. 可转债操作全集

| 类别 | 操作 | code / 子类型 | 落流水/持仓 | 记账口径与处理 |
|---|---|---|---|---|
| 一级申购 | 新债申购 | `bond_ipo_apply` | 否（事件，可忽略） | 申购无需缴款，不建持仓不冻资 |
| 一级申购 | 中签入账 / 配售缴款 | `bond_allot` | 是（买入） | 数量×面值 100 入账，现金扣款；同花顺「新股入账/配售缴款/入账」 |
| 二级交易 | 买入 / 卖出 | `buy` / `sell` | 是 | 价格×数量 + 费用 |
| 转股 | 可转债转股 | `bond_convert`（两腿） | 是 | 账面价值结转（`apply_carryover`）；债腿=账面成本，股腿承接，碎股现金单列 |
| 转股 | 转股零款 | `bond_convert_fraction`（或归入转股组） | 是（现金） | 同花顺「转股零款」；不建持仓 |
| 兑付退出 | 到期兑付 | `bond_redeem` + `kind=maturity` | 是 | 到账净额口径（含息扣税）；`position_bond_command` |
| 兑付退出 | 强赎兑付 | `bond_redeem` + `kind=force_redeem` | 是 | 同上；强赎期提示可转股，不自动替用户选 |
| 兑付退出 | 回售兑付 | `bond_redeem` + `kind=put` | 是 | 同上；同花顺「债券转股回售」按腿/金额归位 |
| 利息/税 | 债券兑息 | `bond_interest` | 是（现金收入） | 同花顺「债券兑息」 |
| 利息/税 | 兑息扣税 | `bond_interest_tax` | 是（税） | 同花顺「债券兑息兑付 / 股息红利差异扣税」；与兑息配对 |
| 条款事件 | 下修转股价 | `bond_adjust` | 否 | 更新 `convertible_bond_terms` + `convertible_bond_adjust_logs`，影响转股计算 |
| 条款事件 | 强赎公告/最后转股日/停止转股 | `bond_redeem_notice` | 否 | 更新条款/提示；作为识别置信度依据 |
| 条款事件 | 回售申报期/公告 | `bond_put_notice` | 否 | 只提示；到账才落 `bond_redeem(kind=put)` |
| 其他 | 转托管 | `transfer` | 是（两腿） | 与现有转托管同一执行器 |
| 其他 | 质押/解除质押/非交易过户 | `other` | 否 | 仅留痕或忽略 |

**转股不是「强制转股」**：强赎是发行人的赎回动作（`bond_redeem.force_redeem`）；
持有人可在最后交易日/最后转股日前**自行选择转股**（`bond_convert`）或接受强赎兑付。
系统给两个建议项，不自动替用户决定；日期/强赎状态只作提示与置信度，不单独判账。

**可转债识别判据**：

1. 两腿配对：债腿 `withdraw`/零价 `sell` + 同日同账本正股 `deposit`；
2. 面值守恒：`|股腿金额 − 债面值| ≤ max(1股价格, 面值×0.5%)`；
3. （转股价可得时）`stock_qty ≈ bond_qty×100/convert_price`（允许碎股）；
4. 日期在转股期 / 最后转股日前（条款日期缺失时只降级，不否决）；
5. 零价卖出**不是**单独判据：同日配到股票转入=转股；配到现金到账=兑付；配到换场=转托管；
   没有配对腿=待核对（不猜）。
6. 高置信（1+2+3 或操作名明确）→ 自动 `bond_convert` + 标注 `auto_applied`；
   否则 `pending_review`。

**需要补的条款数据**：`convertible_bond_terms` 缺转股起始日/最后转股日/强赎公告日/最后交易日/
停止交易日/到期兑付日/回售期；从东财 `RPT_BOND_CB_LIST`（已有 `start_date/expire_date/transfer_price`，
具体列名需实测）与集思录 `bond_cb_redeem_jsl` 补可空列；缺数据降级候选，不阻断。

## 4. 股票操作分类（含北交所）

| 操作 | code / 子类型 | 落流水/持仓 | 说明 / 上游别名 |
|---|---|---|---|
| 买入 / 卖出 | `buy` / `sell` | 是 | 含 A 股/北交所；港股通另加币种与费用字段（二期） |
| 现金分红 | `dividend_cash` | 是（现金） | 同花顺「红利入账」等；A 股现金分红 |
| 红利税补扣 | `dividend_tax` | 是（税） | 同花顺「股息红利差异（扣税）」；与持仓/分红关联 |
| 送股 / 转增 / 拆细 | `split` | 是（份额调整，无现金） | 同花顺「送股」；同股数增加、均价摊薄 |
| 新股申购 | `stock_ipo_apply` | 否（事件） | 无需缴款，仅记录/忽略 |
| 新股中签缴款/入账 | `stock_ipo_allot` | 是（买入） | 同花顺「新股入账」；按发行价现金+股份 |
| 配股缴款 | `stock_rights` | 是（买入） | 按配股价；同花顺「配售缴款」 |
| 配股退款退息 | `other_income`（或 `dividend_cash`） | 是（现金） | 同花顺「配股退款退息」 |
| 股份转入 / 转出 | `transfer_in` / `transfer_out`（按场景成组） | 是 | 同花顺「股份转入/转出」；非交易过户/跨市场转托管 |
| 转托管（场内/跨市场） | `transfer`（两腿） | 是 | 与现有转托管同组口径 |
| 股息红利差异扣税 | `dividend_tax` | 是 | 已并入红利税 |
| 融资融券类（担保品划入/划出、融资买入、融券卖出、还款还券） | `margin_*`（二期） | 是 | 两融是独立账户语义，先登记为二期，不在本期混进普通买卖 |
| 质押/解除质押/非交易过户（无资金） | `other` / 忽略 | 否 | 只留痕，不臆造流水 |
| 场内 ETF/LOF 买卖 | `buy` / `sell` | 是 | 与股票同执行器，asset_class=fund(venue=EXCHANGE) 或 etf |

## 5. 场外基金操作分类

| 操作 | code | 落流水/持仓 | 说明 / 上游别名 |
|---|---|---|---|
| 认购（募集期） | `fund_subscribe`（`phase=ipo`） | 是 | 同花顺「开放基金申购」/天天基金；确认日 T+n、在途份额 |
| 申购（含定投） | `fund_subscribe`（`drip=true` 或独立 `fund_drip`） | 是 | 金额主量，份额按确认净值后补；同花顺「基金申购拨出」 |
| 赎回 | `fund_redeem` | 是 | 份额主量，金额按净值；同花顺「基金赎回拨入/赎回」 |
| 现金分红 | `dividend_cash` | 是（现金） | 同花顺「基金红利拨入」/天天「现价分红」 |
| 红利再投资 | `dividend_reinvest` | 是（份额增加，无现金） | 天天「分红再投」/同花顺；不并入现金分红 |
| 基金转换 | `fund_convert`（两腿：出+入） | 是 | 同花顺「基金转换出/入」/天天「超级转换」；两腿同组、费用口径各计 |
| 基金拆分/份额折算 | `split` | 是（份额调整） | 份额变、总资产不变 |
| 转托管（场外转场内/跨销售机构） | `transfer`（两腿） | 是 | LOF 转托管现有实现 |
| 申购/认购退款 | `fund_refund`（现金） | 是 | 确认失败/比例配售退款；等价 `deposit` 类现金 |
| 定投计划（计划本身） | `fund_drip`（在 `recurring_plans` 表，不落流水） | 否 | 到扣款日生成 `fund_subscribe` |
| 基金红利税 | 无（境内公募分红暂免） | — | 不开 |
| 场内基金申购/赎回（LOF/ETF 一二级市场） | `fund_subscribe` / `fund_redeem`（venue=EXCHANGE） | 是 | 与场外按 venue 区分；份额/金额口径同基金 |

## 6. 其它品类登记（避免以后漏）

- `money_fund`：买入/卖出（按金额记账、不按份额）、收益结转（`dividend_cash`）——沿用现有货基口径；
- `reverse_repo`：逆回购做/到期回款（`reverse_repo` + `reverse_repo_settle`）——现有 D114 已单独入口，纳入注册表；
- `portfolio/advisor`：建仓/调仓/赎回（按组合净值/份额）——后续接入同一注册表；
- `bank_wealth/deposit`：买入/到期回款/利息——后续接入。

## 7. 映射关系整理（现状 → 注册表）

- 删除并列的 `THS_OP_TYPE_MAP`（core/constants）与 `THS_OP_MAP`/`FUND_OP_MAP`/`STOCK_OP_MAP`（mappings）双表，
  统一收进各 `OperationSpec.aliases`；
- MCP 行映射（`mcp_flow.py`：股票 6 种 opName + `债券兑付` 合成；基金 6 种 opName）改为产出 operation_code；
- 天天基金/标准模板/AI OCR 映射同样走 aliases；
- 未登记别名必须出错误行（带原文），不静默丢；
- 任何新平台接入只需在 registry 加别名/字段映射，不新建业务分支。

## 8. TODO（分阶段，完成后勾掉）

- [ ] **P0 设计文档**：本文件（分类 + 标注 + 识别判据 + 映射矩阵）——完成后进入实现。
- [ ] **P1 基础设施**：`asset_operations` 注册表模块 + `transactions` 五个标注列迁移/模型/读写
  （`operation_code/origin/status/rule/evidence`）+ `/api/meta/asset-operations/` 只读出口 +
  排查 CLI（按 origin/status/rule 过滤、`--explain`）；普通 buy/sell 先接最小标注；回归网 + 守卫（防 op 列表重新分叉）。
- [ ] **P2 可转债收口**：`bond_convert` 自动识别（两腿配对+面值守恒+转股价/日期）与手动录入表单；
  `bond_redeem` 三子类型（maturity/force_redeem/put）统一命令 + 手动入口；`bond_interest`/tax 配对；
  `bond_allot`/`bond_ipo_apply`；补条款日期字段（可空，缺数据降级）；`operation_*` 标注全覆盖；
  旧 `改一个转股/兑付` 补丁式入口退役到工作台降级出口；回归网（含真样本 SH113672/SH603327）。
- [ ] **P3 股票/场内基金**：`split/dividend_tax/stock_rights/stock_ipo_allot/transfer` 等迁入注册表；
  手动记账页按资产类别从 `/api/meta/asset-operations/` 渲染；`manualEntryModel.ts` 硬编码退役；
  统一 `THS_OP_MAP`/`constants.THS_OP_TYPE_MAP`。
- [ ] **P4 场外基金**：`fund_subscribe/fund_redeem/fund_drip/dividend_reinvest/fund_convert/transfer/fund_refund/split`
  迁入注册表；天天基金/同花顺 MCP/标准模板别名统一；基金转换/转托管两腿共用执行器；
  手动记账按基金操作集渲染。
- [ ] **P5 其它品类**：money_fund / reverse_repo / portfolio / bank_wealth 接入注册表；
  清理旧零张 seed（同批 103 条转债买入 + 75 条转债卖出）与重复流水遗留；
  加机器守卫：所有导入别名必须指向 registry 存在的 code，前端不得再硬编码操作数组。
- [ ] **每阶段验收**：后端 pytest（单进程）、前端 typecheck/lint、对应守卫、历史样本回归（SH113672 等）；
  标注字段可筛选、自动入账可撤销、低置信只出候选。

## 9. 边界与风险

- 不改 `conventions.md` 冻结区；尽量不新增 `txn_type` 枚举（沿用现有码 + extra 语义 + operation_code）；
- 两融、期权、港股通费用/币种口径暂列二期，不在本期顺手扩；
- 强赎/到期/回售的判定依赖条款日期，缺失时只能给候选，禁止硬猜；
- 本轮先做文档与 P1，后续每阶段单独 PR，不把大改和 bug 修复捆在一起。
