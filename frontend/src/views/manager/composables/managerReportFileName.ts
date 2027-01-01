// 经理研究报告的下载文件名（纯函数，可单测；不依赖 Vue / API）。
//
// 为什么单独成模块：文件名口径是「导出产物对外的名字」，用户会在下载中心 /
// 文件系统里看到它——**不得出现内部编码**（路由上的 mgrCode 可能是
// `MGR_<hash>` 命名空间派生码）。而 `useManagerReportExport` 依赖 @/api/products
// 的取数链路，纯函数放在一起会让单测拖着整条 API 依赖跑。

/** 去掉控制字符（文件名里不可能合法出现；逐字符过滤，避开正则控制字符类）。 */
function stripControlChars(text: string): string {
  let out = "";
  for (const ch of text) {
    if (ch >= " ") out += ch;
  }
  return out;
}

/**
 * 文件名片段清洗：去掉各系统非法字符（`\ / : * ? " < > |`）与控制字符，
 * 空白折叠成单个空格，去首尾空白与结尾的点（Windows 不接受以 `.` 结尾）。
 */
export function sanitizeReportNamePart(
  name: string | null | undefined
): string {
  const cleaned = stripControlChars(name ?? "").replace(/[\\/:*?"<>|]/g, "");
  return cleaned
    .replace(/\s+/g, " ")
    .trim()
    .replace(/[.\s]+$/, "");
}

/** 本地时区的 `YYYYMMDD`（导出文件名用，不引入日期库）。 */
function reportDateStamp(date: Date): string {
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, "0");
  const d = String(date.getDate()).padStart(2, "0");
  return `${y}${m}${d}`;
}

/**
 * 经理研究报告的下载文件名：`<姓名>-基金经理研究报告-<YYYYMMDD>.html`。
 *
 * **不含内部编码**（`MGR_<hash>` 对用户没有意义，且会泄漏内部标识）；
 * 姓名缺失或清洗后为空时退化为 `基金经理研究报告-<YYYYMMDD>.html`。
 */
export function managerReportFileName(
  name: string | null | undefined,
  date: Date = new Date()
): string {
  const safe = sanitizeReportNamePart(name);
  const subject = safe ? `${safe}-` : "";
  return `${subject}基金经理研究报告-${reportDateStamp(date)}.html`;
}
