/**
 * 匹配抽屉的「搜不到」提示判据（纯函数，可测）。
 *
 * 为什么要有这个文件：这些产品（银行理财 / 养老保障管理产品）**不在公募基金名录**里，
 * 搜不到是预期行为而非故障（金牛「银行理财数据库」实测不收养老保险公司产品，
 * 见 docs/working-notes/licaitong-bank-wealth-import-2026-12-14.md §7）。
 * 但界面如果只是静默 0 结果，用户会以为搜索坏了、或以为系统支持这类产品。
 *
 * 判据只回答一个问题：**这次真的搜过、且确实 0 条**才提示。
 * - 未搜索过（刚打开抽屉、搜索框还预填着产品名）不提示 —— 否则一进抽屉就满屏
 *   「未搜到」，把「什么都没发生」说成「搜过了没有」；
 * - 搜索中（`searched` 未置位）不提示；
 * - 有候选时当然不提示。
 */

/** 搜索输入为空时的占位（与抽屉 placeholder 同源，避免两处文案漂移）。 */
export const MATCH_SEARCH_PLACEHOLDER = "输入产品名称或代码搜索";

/** 有候选时不显示；搜过且零候选才显示。 */
export function shouldShowNoMatchHint(
  results: unknown[] | undefined,
  searched: boolean
): boolean {
  return searched === true && Array.isArray(results) && results.length === 0;
}

/** 「搜不到」时给用户的说明：讲清原因 + 真实出口（未匹配不会被导入）。 */
export const NO_MATCH_HINT_TEXT =
  "未搜到匹配项。银行理财、养老保障管理产品不在公募基金名录中，可改用产品全称或登记编码再试；未匹配的记录不会被导入。";

/** 常驻底部说明：把「不填」的后果说在前面，避免用户以为跳过只是少几个标记。 */
export const UNMATCHED_SKIP_HINT =
  "未匹配的记录不会被导入，可在导入后用「快速记账」单独补录。";

/** 抽屉标题 / 描述：品类已含银行理财，不再自称「基金」。 */
export const DRAWER_TITLE = "匹配产品代码";
export const DRAWER_DESC =
  "以下产品缺少代码，请根据名称搜索匹配。选中后将自动应用到所有同名记录。";
