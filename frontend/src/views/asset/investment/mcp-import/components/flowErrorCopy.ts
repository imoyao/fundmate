/**
 * 错误行补录出口的纯口径（P4 §2.3，docs/design/import-ui-unification.md）。
 *
 * 组件内的 `copyRaw` 只负责剪贴板与消息提示；文本构造抽在这里，让「复制出来
 * 长什么样」能被 node 环境的 vitest 直接钉住（仓库 vitest 无 DOM、无
 * @vue/test-utils，见 watchlist/__tests__/quickTypeModel.spec.ts 的约定说明）。
 */

export type RawEntry = { label: string; value: string };

/**
 * 天天基金连接器原始字段 → 中文标签。
 *
 * 上游 error 行携带的是 `dict(trade)` 原样透传（`connector_flow._bad_row`），键名是
 * 业务键（businessType/onWay…）。普通用户看不懂业务键，展示层一律翻成中文；
 * 未在表里登记的非天天基金键走 `键名` 兜底（MCP 其他来源仍可读）。
 */
const RAW_FIELD_LABELS: Record<string, string> = {
  businessType: "业务类型",
  businessCode: "业务代码",
  confirmCount: "确认份额/金额",
  applyCount: "申请份额",
  confirmDate: "确认日期",
  fundCode: "基金代码",
  fundName: "基金名称",
  orgFundCode: "转出基金代码",
  orgFundName: "转出基金名称",
  tradeId: "交易号",
  tradeTime: "交易时间",
  tradeType: "交易类型",
  statusText: "交易状态",
  onWay: "在途",
  detail_error: "详情获取失败原因",
  opName: "上游操作名",
  entryDate: "成交日期",
  stockCode: "证券代码",
  stockName: "证券名称",
  entryCount: "数量",
  transCount: "份额",
  entryPrice: "单价",
  entryMoney: "金额",
  transAmount: "金额",
  entryCost: "成本金额",
  feeTotal: "费用合计",
  remark: "备注"
};

/**
 * 对用户没有解释价值的字段，不进展示也不进复制文本。
 *
 * `detail_error` 单列隐藏：抽屉顶部「无法导入的原因」已经展示同一句（且经
 * friendlyError 人话化），原始字段里再来一行「详情获取失败原因」只是重复。
 */
const RAW_HIDDEN = new Set([
  "accountType",
  "valid",
  "future",
  "transferFeeRate",
  "commissionRate",
  "detail_error"
]);

/**
 * 技术错误文案 → 普通用户能看懂的说法。
 *
 * 只做展示层翻译，不改后端返回的原始 `error`（后端日志仍按原文定位）。
 * 未命中的文案原样返回，避免把未知错误说成另一回事。
 */
export function friendlyError(message: string | undefined | null): string {
  const text = String(message ?? "").trim();
  if (!text) return "上游没有说明失败原因，请稍后重试";
  if (text.includes("HTTP 401")) {
    return "天天基金暂时无法核验这笔流水，请稍后刷新重试；若持续失败，请重新连接天天基金";
  }
  return text;
}

/** 单条原始字段的可读值：空占位符不展示，布尔值翻成中文 */
function readableValue(value: unknown): string | null {
  if (value === null || value === undefined) return null;
  if (typeof value === "boolean") return value ? "是" : "否";
  const text = String(value).trim();
  if (!text || ["--", "-", "/", "—", "None", "nan"].includes(text)) return null;
  return text;
}

/**
 * 过滤后的原始数据条目：按 RAW_FIELD_LABELS 顺序优先、中文标签，未知键兜底键名。
 * 已知键先列（顺序稳定、用户先看到关键字段），其余键再按原始顺序补齐。
 */
export function buildRawEntries(raw: unknown): RawEntry[] {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return [];
  const source = raw as Record<string, unknown>;
  const entries: RawEntry[] = [];
  const listed = new Set<string>();
  const push = (key: string): void => {
    if (RAW_HIDDEN.has(key) || listed.has(key)) return;
    const value = readableValue(source[key]);
    if (value === null) return;
    entries.push({ label: RAW_FIELD_LABELS[key] ?? key, value });
    listed.add(key);
  };
  Object.keys(RAW_FIELD_LABELS).forEach(push);
  Object.keys(source).forEach(push);
  return entries;
}

/**
 * 上游原始数据 → TSV 文本（`键\t值` 每行一条）。
 *
 * 返回 null 表示没有可复制内容（组件据此提示，而不是复制出空串让用户
 * 以为复制成功）。TSV 而非 JSON：目标场景是贴进 Excel / 备注里肉眼核对。
 */
export function buildRawCopyText(entries: RawEntry[]): string | null {
  if (!entries.length) return null;
  return entries.map(item => `${item.label}\t${item.value}`).join("\n");
}
