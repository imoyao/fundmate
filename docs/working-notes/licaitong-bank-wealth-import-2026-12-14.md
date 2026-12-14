---
title: 理财通非基金产品导入口径（银行理财 / 养老保障 / 资管）
---

# 理财通非基金产品导入口径（银行理财 / 养老保障 / 资管）

> 决策日期：2026-12-14。触发：理财通导入截图里「泰康养老汇选悦泰」「光大理财阳光碧悦活1号」等在「匹配基金代码」抽屉搜不到。
> 关联：#931（银行理财进 positions / D121）、#3407/#3410（金牛全市场目录）、#2854（理财通解析器）、D70（balance 强制口径）。
> 本文只定**导入通路**口径，不改银行理财的录入/估值总则（见 `bank-wealth-entry-design-2026-11-19.md`）。

## 0. 一句话

理财通导入的「非基金产品」不新开品类、不按名字猜、不用产品名当身份键——**复用 `bank_wealth` + `balance`，身份键取金牛代码或登记编码，品类由用户在匹配抽屉里显式选择**。

## 1. 问题定性（三件事分开）

| 症状 | 根因 | 归属 |
|---|---|---|
| 搜索框搜不到这些产品 | 抽屉走 `searchFunds → /api/funds/search/`（本地 Fund 表 + akshare 公募名录），按设计不含理财/养老保障 | 搜索链路，非 bug |
| 搜到了也存错口径 | `setRowsCode` 只写 symbol 不改 type；落库 `asset_type=row.get('type')` 仍是 fund | 数据口径，本文要解决 |
| 养老保障产品没有专属品类 | 行为契约（无公开净值 / 无市场场所 / 进收益）与 `bank_wealth` 逐行相同 | 品类边界，复用不新建 |

`licaitong_fund.py:21-23` 早就写明「非基金类（养老保障 / 银行理财 / 资管）不按名字猜品类，产出无代码 fund 行，由预览页拦住」——本次是给这条**拦住的路**补一个出口，不是推翻它。

## 2. 口径六条

### 2.1 品类判定：靠"名录反查不到" + 用户显式选择，不靠名字猜

解析层不变：照常产出无码 `fund` 行。「匹配基金代码」抽屉扩义为「匹配产品」，每个缺码卡片同时给**基金候选**与**银行理财候选**。用户选哪类就按哪类落，系统不替他定性。

> 反例钉住：`asset_type_scope.py` 的教训——「宝盈」133 只基金名都含「宝」，按名字猜会把整批误判成货基（只记流水不建持仓、且无报错）。

### 2.2 交互形态不变

搜索框 → 选中 → 应用到所有同名记录。理财通几十条记录只有这个批量入口现实可行。区别只在搜索源扩到聚合端点、结果按品类标注。

### 2.3 身份键（symbol）：两代共存，禁用产品名临时码

- 命中金牛目录候选 → 用目录 `code`（金牛代码，**份额级**，A/B/C 款各有独立代码）；
- 目录搜不到、用户手填 → 用**产品登记编码**（大写去空白归一，参照 `useSecuritySearch.ts:64-77` 的 bank 账户手填口径）；
- **绝不用产品名当 symbol**：#931 已否决 `BW_`+名称归一化临时码（同一产品不同写法会分裂成多条持仓，后续要写补码+合并迁移）。

### 2.4 落库口径：type 与 balance 必须同时成立（硬约束）

`position_buy_command.py:174` 的 `mode = data.get('valuation_mode') or ValuationMode.NAV.value` 默认 nav；导入链路（`_build_import_data` / `operation_dispatch`）**全程不传 valuation_mode**。若只把 type 改成 `bank_wealth`，`:287-291` 的 `_assert_balance_only_asset_type` 直接抛 `ValueError`——导入当场失败。

落点：导入派发层 `operation_dispatch.py`（非冻结文件）的 `_inject_balance_mode_for_import`——buy/deposit 派发前，若品类在 balance-only 集合且调用方未显式传 mode，就注入 `valuation_mode='balance'`：

```python
if not data.get('valuation_mode'):
    asset_type = data.get('asset_type') or data.get('type')
    if asset_type in _BALANCE_ONLY_ASSET_TYPES:
        data['valuation_mode'] = ValuationMode.BALANCE.value
```

为什么不改通用的 `run_buy_or_deposit`（`position_buy_command.py`，冻结 691 行）：① 它是所有买入入口的汇合点，改它影响面大；② 冻结文件净增一行即红，单行表达式又超 ruff 120 字符。放在导入派发层则只影响导入路径，显式传 mode 的快速记账/手工入口零影响。判据仍取后端权威集合 `_BALANCE_ONLY_ASSET_TYPES`（D70），不在前端复制。落库结果 `quantity=0`、`amount → market_value_override`（`position_buy_command.py:211-213,536-537`）。

### 2.5 预览页：balance 行按"无份额也完整"处理

`fillNavForRows`（`codeBinding.ts:78`）只对 `type === "fund"` 取净值——改成 `bank_wealth` 后自动跳过，正确。`isRowBlocked`（`previewPredicates.ts:156-169`）目前把「无数量或无价格」判为待补全，但 bank_wealth 是 balance 模式、份额恒 0，须加品类豁免（与 `money_fund`/`reverse_repo` 同一行，不新增分支）：

```
if (row.type === "money_fund" || row.type === "reverse_repo" || row.type === "bank_wealth") return false;
```

`feeDiffOf`（`:71-81`）在 qty≤0 时返回 0，`isAmountMismatch` 不会误报——无需改动。

### 2.6 告知义务

balance 意味着净值波动靠人工更新市值。匹配成功的提示里必须写明，否则用户以为系统会自动跟净值。

## 3. 明确不做

- ❌ 按名称自动静默改品类（名录缺失的真基金会误判成理财）；
- ❌ 新建 `pension_wealth` 品类（行为契约与 `bank_wealth` 相同，收益分层/venue/balance 集合要同步扩，成本大于标签精度收益）；
- ❌ 承诺养老保障产品一定搜得到——**已实测：上游不收此类**（见 §6），搜不到走 2.3 手填登记编码；
- ❌ 在冻结文件 `orchestrator_parse.py` / `orchestrator_commit.py` 里加字段（它们分别贴着 509 / 619 行基线，只减不增）。

## 4. 落地清单（实现阶段）

| 端 | 文件 | 改动 |
|---|---|---|
| 前端 | `FundMatchDrawer.vue` | 搜索 `searchFunds` → `searchAssets`；结果按 asset_type 标注；选中理财候选时写 symbol + 改 type + 提示 balance |
| 前端 | `codeBinding.ts` | 补码入口支持同时改 type（与 symbol 一起作废指纹） |
| 前端 | `previewPredicates.ts` | `isRowBlocked` 加 bank_wealth 豁免 |
| 后端 | `operation_dispatch.py` | 导入派发前对 balance-only 品类注入 `valuation_mode='balance'` |
| 测试 | 前端 `codeBinding.spec.ts` / 新 `FundMatchDrawer` 逻辑用例 | 反向验证：选基金候选必须保持 `type='fund'` + 走 nav |
| 测试 | 后端 `test_position_buy_validation.py` 或新用例 | 反向验证：非 balance 品类不传 valuation_mode 仍为 nav |

## 5. 验收标准

- 理财通导入「泰康养老汇选悦泰」等行，匹配抽屉能返回银行理财候选（**限上游收录的品类**；养老保障管理产品上游不收录，此条对它们不成立，见 §6）；
- 选中银行理财候选后：对应行 `type='bank_wealth'`、`symbol` 为金牛代码或登记编码、`quantity=0`；
- 确认导入不抛 `ValueError`，落库 `asset_type='bank_wealth'`、`valuation_mode='balance'`、市值=金额；
- 这些行不再被 `isRowBlocked` 拦进「数量/价格缺失」桶；
- 选基金候选的行：`type` 保持 `fund`、继续按 nav 取净值回填份额（反向判据）；
- 同 symbol 在账户下已有非 bank_wealth 持仓时仍按 `:292` 拒绝（不静默串账）；
- 守卫脚本 `guard_service_size.py` / `check_vue_size.mjs` / `check_view_thickness.py` 全绿。

## 6. 风险与替代方案

- **目录搜不到**：金牛目录可能不收录个人养老保障管理产品。替代=用户手填登记编码（2.3），仍可正确落 `bank_wealth`+balance；不做产品名临时码。
- **balance 市值不自动更新**：用户须手动维护余额。这是 D70 既定口径，非本次退化；已在提示中告知。
- **改 mode 的影响面**：落点选在导入派发层 `operation_dispatch.py`（非冻结文件），不动冻结的 `position_buy_command.py` / `orchestrator_parse.py`。仅对 `asset_type in _BALANCE_ONLY_ASSET_TYPES` 且调用方未显式传 valuation_mode 时注入 balance；快速记账等显式传 mode 的路径不覆盖，其它品类逐字不变。反向用例（变异探针已验证转红）钉住。
- **同 symbol 跨品类冲突**：若账户下已有一条同 symbol 的 `fund` 持仓（用户此前手动误导过），本次按 `bank_wealth` 导入会触发 `position_buy_command.py:292` 的 ValueError——这是防串账的设计保护（不静默把钱并进基金持仓）。用户须先清理/更正旧持仓再导；不在导入侧绕过该校验。

## 7. 实测：金牛上游对「养老保障管理产品」的收录边界（2026-12-14）

实施前用主仓 `.env` 凭据直接打上游 `query_wide_daily`（只读，不落库）实测：

| 关键词 | 满足条件总数 | 说明 |
|---|---|---|
| `稳`（对照，验证探测有效） | 有结果 | 返回真实银行理财行 + 完整分页元信息 |
| `泰康` | **0** | 上游无任何泰康产品 |
| `悦泰` / `汇选` | **0** | — |
| `养老保障` | **0** | — |
| `养老` | 52 | 全部是**银行理财子**的养老理财（建信理财安享养老理财等） |

上游自报元信息：`数据来源 = 金牛银行理财数据库`，`筛选方式 = 模糊匹配（LIKE）`。即关键词写法不是原因。

**结论**：金牛银行理财数据库的收录口径是「银行理财子发行的理财产品」，**不含养老保险公司发行的个人养老保障管理产品**（泰康养老这类主体根本不在库）。因此：

1. 换聚合搜索接口 vs 换回 `searchFunds`，对这类产品**结果都是 0**——不是接口问题，是数据源边界；
2. 它同时也证明「复用 `bank_wealth` 不新建 `pension_wealth`」是划算的：系统里没有它的位置，上游也没有，为它单开品类只会得到一个永远搜不到、只能手填的空壳；
3. 现实路径只有 2.3 手填（登记编码或金牛代码），搜不到是**预期行为不是缺陷**，UI 需给出明确提示而非静默 0 结果。

> 本地 `bank_wealth_products` 表当时仅 985 行（历史定向补拉累积），也不含泰康——但这不是判据（本地表本就不是全量）；判据是上游总数为 0。

[^]: 备注：本节为只读实测，未写入真库。

