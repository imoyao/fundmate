[AI 创建] · AI-Created-By: CodeBuddy AI · 2026-12-02

## 解决谁的什么问题

手动记账时确认日由系统按 T+1/T+2 推算，但推算与实际不符（QDII T+2、节假日顺延、暂停申赎、券商口径差异）时，用户**没有任何入口修正确认日**——流水页只能改交易日，确认日永远错下去（对账时两列口径对不上，正是 #3384 排查中「确认日冒充交易日」的日常形态）。本卡把确认日变成可编辑字段，并把两列日期的联动规则收口成明确的三条。

## 编辑规则（本次收口的口径）

1. **改交易日期 ⇒ 自动重算确认日**（基金走 `useFundTradeDate` 推算并拉净值，股票/可转债确认日恒等于交易日）——联动单向，最后改的交易日说了算，会覆盖手改的确认日；
2. **手改确认日 ⇒ 不回写交易日期**，随 PATCH payload 独立送出（`buildUpdatePayload` 原本就送 `confirm_date`，只是此前没有输入入口）；
3. **确认日不得早于交易日期**——后端服务层终值守卫（两列都是编辑入口，单改一列可能把另一列落在过去，故在 `_patch_ledger_transaction` 用终值统一把关），兼容存量 `trade_date` 带时分秒的行与 `trade_date IS NULL` 的历史行。

## 验收标准

- 后端守卫：`test_edit_confirm_date_earlier_than_trade_date_rejected`、`test_edit_trade_date_earlier_than_existing_confirm_date_rejected`、`test_edit_confirm_date_equal_or_after_trade_date_ok`、`test_edit_confirm_date_guard_skips_null_trade_date`、`test_edit_confirm_date_guard_handles_datetime_trade_date`（backend/tests/services/test_transaction_edit_audit.py，9 passed）
- 前端联动：`useTransactionEditForm.spec.ts` 三例——改交易日重算确认日（覆盖手改值）、手改确认日不回写交易日随 payload 独立送出、推算失败提示手填仍可保存
- 存量编辑回归不受守卫影响：`tests/domains/test_ledgers.py` + `test_transaction_edit_audit.py` + `test_nav_pending_backfill.py` 159 passed
- `TransactionEditDialog.vue`（296 行）与 composable 均低于 400 行门禁，`check_vue_size --baseline` exit 0；tsc / eslint / prettier / ruff 全部通过

## 风险

- PATCH 是既有接口（`PATCH /api/ledgers/{id}/transactions/{tid}/` 本就接受 `confirm_date`），本次是前端入口开放 + 后端加守卫；守卫为新增 400，若真机存在「确认日早于交易日」的合法业务（未发现）会被拦，届时按错误信封提示核对
- 股票/可转债不显示确认日输入框（确认日=交易日联动保持原样）；确认日清空允许（后端 None = 未确认），不留必填墙
- 审计留痕（transaction_edit）对 confirm_date 的记录沿用既有 changed 字段逻辑，无需改动

## 替代方案

- 曾考虑「确认日改为派生只读 + 提供偏差登记表」：违背「以交易日记账、确认日登记」的两列语义，且用户要求的就是可编辑入口，放弃
- 曾考虑「改确认日同时反推交易日」（双向联动）：确认日推算不可逆（T+1/T+2 受 15:00、假期影响），反推必然造数；定案单向联动 + 手改不回写
- 曾考虑「只在对账工作台加编辑入口」：流水页/账本页共用同一弹窗，改一处全场景受益，无需为对账另起炉灶
