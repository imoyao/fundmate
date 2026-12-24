/**
 * 匹配抽屉的提示文案与判据（纯函数，可测）。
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

/**
 * 「搜不到」时给用户的说明：讲清原因 + 真实出口。
 *
 * 文案**必须指向抽屉自己的手填入口**：这些产品搜不到就只能填代码，
 * 而抽屉外没有别处可填（预览页的代码编辑只开放给打新中签）。
 */
export const NO_MATCH_HINT_TEXT =
  "未搜到匹配项。银行理财、养老保障管理产品不在公募基金名录中，可改用产品全称或登记编码再试，或用下方「手动填代码」直接填入。未匹配的记录不会被导入。";

/** 手填入口的按钮文案（搜不到时是唯一出口，常驻可见） */
export const MANUAL_ENTRY_TEXT = "搜不到？手动填代码";

/** 手填输入框占位：给一个真实存在的形态，避免用户以为是长描述 */
export const MANUAL_INPUT_PLACEHOLDER = "代码，如 000356 / C10xxxx";

/** 手填的后果说明：查得到的会回填净值，查不到只是记一笔，不校验名录 */
export const MANUAL_HINT_TEXT =
  "手填代码不做名录校验：能取到净值的会自动回填，取不到的按金额记账，导入后可再修正。";

/** 手填代码的最长长度（银行理财登记编码 14 位 + 余量） */
export const MANUAL_CODE_MAX = 20;

/** 投顾组合自建码上限：与后端 positions.symbol 列宽（30）对齐 */
export const PORTFOLIO_CODE_MAX = 30;

/**
 * 投顾组合自建码前缀。名录前缀（且慢 ZH / 天天 combo 等）**永不使用**——
 * 将来理财通组合若升格进 advisor_portfolios，以同码为关联键（#3647 风险项约定）。
 */
export const PORTFOLIO_CODE_PREFIX = "LCT-";

/** 「记为投顾组合」入口按钮文案（与「手动填代码」并排的第二个出口） */
export const PORTFOLIO_ENTRY_TEXT = "记为投顾组合";

/** 组合态输入框占位：预填默认码，让用户知道可以改 */
export const PORTFOLIO_INPUT_PLACEHOLDER = "组合编码，如 LCT-90后浪";

/** 组合态后果说明：讲清余额口径，避免用户等着净值自动刷新 */
export const PORTFOLIO_HINT_TEXT =
  "投顾组合（如理财通「一起投」）没有公开净值，按余额记账：买入累加市值、卖出扣减市值，导入后可随时手动改市值。";

/** 生成自建码默认值：LCT- + 名称去空白大写，截到列宽 */
export function defaultPortfolioCode(name: string): string {
  const stem = (name ?? "").replace(/\s+/g, "").toUpperCase();
  return (PORTFOLIO_CODE_PREFIX + stem).slice(0, PORTFOLIO_CODE_MAX);
}

/**
 * 组合自建码校验（与 manualCodeError 同基线，另放行中文）：
 * 组合码带中文才有辨识度（「LCT-90后浪」），名录校验不存在也正是这条路的意义。
 * 同样必须挡住 `UNKNOWN`（isMissingCode 会把它判成缺码）。
 */
export function portfolioCodeError(input: string): string {
  const code = normalizeManualCode(input);
  if (!code) return "请填写组合编码";
  if (code === "UNKNOWN" || code === "__CASH__") return "这不是有效编码";
  if (!/^[0-9A-Z\u4e00-\u9fff][0-9A-Z\u4e00-\u9fff._-]{3,}$/.test(code))
    return "至少 4 位，只能用中文、数字、字母、点、横线";
  if (code.length > PORTFOLIO_CODE_MAX) return `最长 ${PORTFOLIO_CODE_MAX} 位`;
  return "";
}

/**
 * 归一化手填代码：去空白、转大写。
 *
 * 用户粘贴时常带空格（「000 356」）或小写字母（银行理财登记编码大小写混排），
 * 直接 trim 会把这些写成不同身份键，落库后同一只产品变成两条。
 */
export function normalizeManualCode(input: string): string {
  return (input ?? "").replace(/\s+/g, "").toUpperCase();
}

/**
 * 手填代码校验，返回空串表示合法。
 *
 * 只做**结构性**校验，不查名录（查不到正是这条路存在的原因）。但必须挡住
 * `UNKNOWN`：券商解析失败时用的就是这个字面量，手填它等于没填——
 * `isMissingCode` 会继续把这行判成缺码，用户却以为已经补过了。
 */
export function manualCodeError(input: string): string {
  const code = normalizeManualCode(input);
  if (!code) return "请填写代码";
  if (code === "UNKNOWN" || code === "__CASH__") return "这不是有效代码";
  if (!/^[0-9A-Z][0-9A-Z._-]{3,}$/.test(code))
    return "至少 4 位，只能用数字、字母、点、横线";
  if (code.length > MANUAL_CODE_MAX) return `最长 ${MANUAL_CODE_MAX} 位`;
  return "";
}

/** 常驻底部说明：把「不填」的后果说在前面，避免用户以为跳过只是少几个标记。 */
export const UNMATCHED_SKIP_HINT =
  "未匹配的记录不会被导入，可在导入后用「快速记账」单独补录。";

/** 抽屉标题 / 描述：品类已含银行理财，不再自称「基金」。 */
export const DRAWER_TITLE = "匹配产品代码";
export const DRAWER_DESC =
  "以下产品缺少代码，请根据名称搜索匹配。选中后将自动应用到所有同名记录。";

/**
 * 基金份额类别（名称末尾的 A/C/E/I/Y 等）。
 *
 * 只用于给候选加一个视觉锚点：A/C 类名称通常只差最后一个字，纯文本并排
 * 最容易点错。ETF/LOF/QDII/FOF 这类字母是品种后缀不是份额类别，先排掉，
 * 否则「华夏沪深300ETF」会被标成「F类」。
 */
const SHARE_CLASS_TAIL = /(?:^|[^A-Z])([ACEIYH])(?:类)?$/;
const NON_CLASS_SUFFIX = /(?:ETF|LOF|QDII|FOF|REITs?)$/i;

export function shareClassOf(name: string): string {
  const trimmed = (name ?? "").trim();
  if (!trimmed || NON_CLASS_SUFFIX.test(trimmed)) return "";
  return SHARE_CLASS_TAIL.exec(trimmed)?.[1] ?? "";
}

/**
 * 名称归一：去噪词 + 全角括号归一 + 去空白。
 *
 * 与后端 `fund_name_match.clean_fund_name` 同口径（去掉 LOF/ETF/联接/发起/指数）。
 * **只用于「像不像同一只」的粗判**，不参与任何写码决策。
 */
export function normalizeFundName(name: string): string {
  let text = name ?? "";
  for (const word of ["LOF", "ETF", "联接", "发起", "指数"]) {
    text = text.split(word).join("");
  }
  return text.replace(/（/g, "(").replace(/）/g, ")").replace(/\s+/g, "");
}

/**
 * 普通搜索结果里是否已有「像样」的命中——决定猜测候选排前面还是排后面。
 *
 * 判据是**归一后 4 字前缀相同**或互相包含（与后端前缀闸门同一思路的粗版）：
 * - 搜索本来就命中了，猜测候选只作补充，排在后面，不把精确命中挤下去；
 * - 搜索只搜出一堆不相干基金（长名称模糊匹配的常态），猜测候选排最前面，
 *   否则用户要在十几条无关项里翻找，等于没补。
 *
 * 之所以要这层判断而不是「有结果就不补」：长名称搜索经常返回十几条**不相关**
 * 结果，按条数判断会让猜测在最需要它的场景下被跳过。
 */
export function hasPlausibleNameMatch(
  names: readonly string[],
  keyword: string
): boolean {
  const target = normalizeFundName(keyword);
  if (!target) return false;
  return names.some(raw => {
    const name = normalizeFundName(raw);
    if (!name) return false;
    if (name.includes(target) || target.includes(name)) return true;
    let idx = 0;
    const limit = Math.min(name.length, target.length, 4);
    while (idx < limit && name[idx] === target[idx]) idx += 1;
    return idx >= 4;
  });
}
