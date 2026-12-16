# 错误行补录预填（连接器导入 → 手动记账）

> 状态：设计定稿（2026-12-16）
> 上游：`docs/design/import-ui-unification.md` §2.3（一期只做了「复制原始数据 + 跳 manual」，明确「不做预填，另开卡」）
> 关联机制：`#2305 重记一笔` 会话快照（`buyLastSubmitted.ts`）、`#3448 只标注不拦`

## 一、问题

连接器流水导入的错误行 popover 已有「复制原始数据（TSV）」+「去手动记账补录」两个出口，但用户跳到 `/investment/manual` 后仍要**凭记忆重敲**——一个错误行往往有 6~10 个字段（日期/代码/名称/数量/价格/金额/费用），手抄既慢又容易抄错，抄错就是错账。

二期的「复制 TSV」只解决「有数据可看」，没解决「数据进表单」。

## 二、为什么现有预填机制不能直接复用

| 机制 | 语义 | 为什么不同构 |
|:---|:---|:---|
| `useTransferTodo` → `prefill-position-id`（转托管/卖出） | **已有持仓**：只交 `position_id`，份额/场所/成本由后端按持仓算 | 错误行是「上游这笔导不进来」，本地**没有对应持仓**，交 id 无从查起 |
| `#2305 重记一笔`（`fm:buy:last_submitted`） | 上一次**成功提交**的同笔交易：只回填产品+账户，金额/日期/份额刻意留空 | 错误行未提交过，且核心诉求就是把上游金额/数量带过来；直接复用会把有意留空的防线拆掉 |

结论：需要**第三条**预填通道——来源是「上游错误行快照」而非「本地持仓」或「上次提交」，且要满足错误行特有的可信度约束。

## 三、设计决策

### 3.1 真相源：`raw` 原始字段，不是结构化字段

`mcp_flow._bad_row()` 给错误行只填 `symbol / name / trade_date / error / ledger_id / raw`。
结构化 `quantity / price / amount / fee` 是 `flow_row` 的默认值（0），**不能拿来预填**——那会把 0 写进表单。真正的数字在 `row.raw` 里（`entryDate / stockCode / entryCount / entryPrice / entryMoney / feeTotal` 等），由 `RAW_FIELDS` 同一张表解析（复用 `flowErrorCopy.ts` 的字段口径，不写第四份映射）。

### 3.2 不替用户决定操作类型（避免第二套映射口径）

错误行之所以是错误行，最常见的原因就是**上游操作名未登记映射**（见 `_bad_row` 的 `上游操作名「…」未登记映射`）。让前端按关键词猜「买入/卖出」再预填，等于在前端重做一遍后端映射——两个口径必然漂移，猜错就是错账。

**判定**：跳转时**不自动选操作类型**，只在 manual 页顶部显示「上游补录」提示条，把上游操作名原文展示给用户，由用户自己选买入/卖出/分红等。选完后，数值字段回填到对应表单。

### 3.3 一次性会话快照（#2305 先例）

- 存储：`sessionStorage['fm:manual:error-prefill']`，结构见 §4；
- 生命周期：manual 页 `onMounted` 读取后**立即删除**（一次性消费）——刷新页面不会二次回填，切走再回来不会污染下一笔记账；
- 纯模块 `errorPrefill.ts` 负责写/读/解析/字段映射，不依赖 Vue/DOM 之外的东西（vitest node 环境可测）；
- 读取失败（损坏/私有模式禁用 storage）：静默降级为「没有预填」，不影响记账页可用性。

### 3.4 回填范围与防线

- **回填**：账户（`ledger_id`，仅当该 id 在当前账户列表里存在）、代码/名称（`symbol/name`，仅当非空）、日期、数量、价格、金额、费用（从 raw 解析，仅当能解出正数）；
- **不回填**：备注（原文已在提示条与 popover TSV 里，塞进备注会让用户误以为那是自己写的）；
- **不自动提交**：回填完 `markFormClean()`（同 #2305 教训），避免一挂载就 isDirty 触发离开确认；但提示条常驻到用户首次编辑或提交，明确「这是上游数据，请逐项核对后再记账」；
- **金额⇄份额联动**：BuyForm 的 `useBuySharesLinkage` / SellForm 的持仓校验照常工作，预填只是给初始值，不绕过任何校验。

### 3.5 `ledger_id` 语义

错误行的 `ledger_id` 是**本地账本 id**（`mcp_flow` 从连接器绑定映射得来，不是上游账户号）——可直接用于 manual 账户选择；若 id 不在当前账本列表（账户被删/换账号），忽略账户预填，其余字段照常带过去，提示条说明「原账户不在列表中，请重新选择」。

## 四、数据契约（纯模块 `errorPrefill.ts`）

```ts
/** 写入：错误行 → 快照（上游字段的最小值，绝不把 flow_row 默认值 0 带进来） */
interface ErrorRowPrefill {
  version: 1;
  opName: string;          // 上游操作名原文（提示条展示，不用来判方向）
  ledgerId: number | null;
  symbol: string;          // 空 = 上游代码不可解析，不预填
  name: string;
  tradeDate: string;       // 空 = 上游日期不可解析，不预填
  quantity?: number;       // 从 raw 解析，正数才带
  price?: number;
  amount?: number;
  fee?: number;
  error: string;           // 不可导入原因（提示条展示）
}
```

解析函数 `parseRawNumbers(raw)`：按 `RAW_FIELDS` 的 key 表取 `entryCount/transCount`、`entryPrice`、`entryMoney/transAmount`、`feeTotal`，用 `Number()` 严格判定（`Number.isFinite` 且 > 0），解析不出的字段省略而非写 0。测试钉住「0 / 负数 / 空串 / 非数字一律不带」。

## 五、UI（像素君交付口径）

提示条 `ErrorPrefillBanner.vue` 放在 manual 卡片顶部（待办卡之前），视觉遵循 import-ui-unification 的语义色词汇：

- `variant="info"`：浅底 + 深墨文字，`--color-warning-ink` 仅用于「请核对」短语（不整条染黄——用户读成「有错」会不敢用）；
- 内容三段：①「从连接器补录：{opName}」→ ② `{error}`（次要色）→ ③「已填 {N} 项，请核对后再记账」+「清除预填」按钮（default 档，32px）；
- 与 `ImportStatusTag` 同一套字阶（`--text-label` / `--text-small`）、同一 focus ring（`--focus-ring`），不新造样式语言；
- 用户点「清除预填」= 删除 sessionStorage 快照 + 重置受影响表单（沿用各表单 `resetForm()`），提示条消失。

## 六、验收判据

- 纯模块 `errorPrefill.ts` 单测：写入/读取/一次性消费/损坏 JSON 降级/raw 数值严格解析（0、负、空、非数字不带）
- 提示条含上游操作名与错误原因、清除按钮可用；不自动选操作类型、不自动提交
- manual 页回填后 `isDirty=false`（切操作类型不弹确认），提示条常驻到首次编辑/提交
- vitest / vue-tsc / eslint / prettier / stylelint / 全部脚本守卫绿
- 实机：真实连接器错误行点「去手动记账补录」→ manual 显示提示条 + 账户/代码/名称/数值回填（仅可信字段），用户自选操作类型后核对提交

