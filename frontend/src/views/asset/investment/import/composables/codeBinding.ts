/**
 * 预览行的「补码」唯一实现（批量修正面板 / 匹配基金代码抽屉共用）。
 *
 * ## 为什么收口
 * 一次补码要做三件事：写 `symbol`、作废预览指纹（`markHashStale`）、按新代码回填
 * 净值与份额。三件事此前在批量入口与匹配抽屉各写一份，且已经漂移——抽屉那份不
 * 做份额修边、也不在取不到净值时归零，于是同一份数据经两个入口补码会得到两种
 * 结果。指纹漏标的后果更重：`confirm` 端会按空 symbol 算出的旧 hash 落库
 * （#3432），两条形似记录撞同一个键。
 *
 * ## 批量口径：一次只补**同一个产品**
 * 「应用到全部」原先把同 asset_type 下**所有缺码行**写成同一个代码。对单标的
 * 交割单（一整份只有一只票）这是对的；对多产品账单（理财通 / 支付宝 / 券商月
 * 结单）就是把几十个产品绑成同一只基金——写进去的是错误持仓，只能靠撤销一层
 * 救回。故批量入口先用 {@link canBulkFillSingleCode} 判范围，多产品直接拒绝，
 * 并指向按产品名分组的「匹配基金代码」。
 *
 * 边界：本模块只读写预览行，不碰向导状态（选中集 / 撤销栈 / 表格刷新仍归
 * `useImportWizard`）——那部分是 UI 编排，放进来就再也拆不出去。
 */

import { navCache } from "@/composables/useNavCache";
import { markHashStale, type PreviewRow } from "./previewRow";
import { isMissingCode } from "./previewPredicates";

/** 目标行覆盖的产品名（去重、去空白；空名称自成一组「未命名」）。 */
export function productNamesOf(rows: PreviewRow[]): string[] {
  return [...new Set(rows.map(row => (row.name ?? "").trim()))];
}

export interface MissingFundGroup {
  name: string;
  count: number;
}

/**
 * 基金匹配抽屉的候选清单。
 *
 * 与「代码未匹配」分区共用 {@link isMissingCode}：券商解析出的缺码既有空串，
 * 也有字面量 `UNKNOWN`。抽屉早先只认空串，于是分区报 47 只、抽屉却一张
 * 卡片都没有——用户看到的就是「按钮点了没反应」。
 */
export function missingFundGroupsOf(rows: PreviewRow[]): MissingFundGroup[] {
  const groups = new Map<string, number>();
  rows.forEach(row => {
    if (row.type !== "fund" || !isMissingCode(row)) return;
    const name = (row.name ?? "").trim();
    if (!name) return;
    groups.set(name, (groups.get(name) ?? 0) + 1);
  });
  return [...groups].map(([name, count]) => ({ name, count }));
}

export interface BulkCodeScope {
  /** 目标行是否同属一个产品名——批量填同一个代码的前提 */
  ok: boolean;
  /** 目标行覆盖的产品名（拒绝时用来告诉用户「有几个」） */
  names: string[];
}

export function canBulkFillSingleCode(rows: PreviewRow[]): BulkCodeScope {
  const names = productNamesOf(rows);
  return { ok: names.length <= 1, names };
}

/** 拒绝文案：说清有几个产品，并给出该走哪个入口。 */
export function bulkCodeRejectMessage(names: string[]): string {
  const sample = names
    .slice(0, 3)
    .map(name => name || "（未命名）")
    .join("、");
  const more = names.length > 3 ? ` 等 ${names.length} 个` : "";
  return (
    `缺码行含 ${names.length} 个不同产品（${sample}${more}），` +
    "一次只能给同一产品补码：基金请用「匹配基金代码」逐个绑定，其余请逐行填写代码"
  );
}

/**
 * 把 `code` 写给这些行（空串即清码），返回真正被改动的行数。
 *
 * 只给**改动的行**作废指纹：值没变说明身份键没被碰过，标脏会让一行白算一次 hash。
 */
export function setRowsCode(rows: PreviewRow[], code: string): number {
  const next = code.trim();
  const changed = rows.filter(row => (row.symbol ?? "") !== next);
  if (!changed.length) return 0;
  for (const row of changed) row.symbol = next;
  markHashStale(...changed);
  return changed.length;
}

/**
 * 把目标行的品类（`type`）改写成 `productType`（空串即复原 fund），返回改动行数。
 *
 * 为什么与 {@link setRowsCode} 分开而不是合成一个「绑定」函数：品类改写只发生在
 * 「匹配产品」抽屉选中银行理财候选时，而基金候选只写码、type 本就是 fund；两个
 * 动作的发生条件不同，合在一起会让基金路径也去碰 type。但**指纹作废纪律相同**——
 * type 是落库身份口径的一部分（后端 `asset_type=row.get('type')`），改了不标脏
 * 会让 confirm 端按旧 hash 落库（同 #3432）。
 */
export function setRowsProductType(
  rows: PreviewRow[],
  productType: string
): number {
  const changed = rows.filter(row => row.type !== productType);
  for (const row of changed) row.type = productType;
  if (changed.length) markHashStale(...changed);
  return changed.length;
}

/**
 * 补码前的行状态快照（撤回/更换的唯一依据）。
 *
 * 为什么需要它：`setRowsCode(rows, "")` 只能把 symbol 清成空串，但券商解析出的
 * 缺码既有空串也有字面量 `UNKNOWN`，品类也可能是匹配时从 `fund` 改成
 * `bank_wealth` 的。清成空串 ≠ 回到原样——撤回后表格显示、缺码判据、落库口径
 * 全变了。所以撤回收的是「补码之前这一行长什么样」，不是「把它清空」。
 */
export interface CodeBindingSnapshot {
  rowKey: string;
  symbol: string;
  type: string;
}

/** 给这些行拍一张补码前快照（按 `_rowKey` 定位，可与行对象解耦）。 */
export function snapshotCodeBinding(rows: PreviewRow[]): CodeBindingSnapshot[] {
  return rows.map(row => ({
    rowKey: row._rowKey,
    symbol: row.symbol ?? "",
    type: row.type ?? "fund"
  }));
}

/**
 * 按快照把 symbol / type 写回，返回真正恢复的行数（= 需要重算指纹的行数）。
 *
 * 只认快照里的行：调用方传进来的可能是「当前同名全部行」，其中原本就带码、
 * 不属于本次匹配的行不在快照里，不能被顺手改掉。
 */
export function restoreCodeBinding(
  rows: PreviewRow[],
  snapshots: CodeBindingSnapshot[]
): number {
  const byKey = new Map(snapshots.map(snap => [snap.rowKey, snap]));
  const changed = rows.filter(row => {
    const snap = byKey.get(row._rowKey);
    if (!snap) return false;
    return (row.symbol ?? "") !== snap.symbol || row.type !== snap.type;
  });
  for (const row of changed) {
    const snap = byKey.get(row._rowKey)!;
    row.symbol = snap.symbol;
    row.type = snap.type;
  }
  if (changed.length) markHashStale(...changed);
  return changed.length;
}

/**
 * 按交易日回填净值与份额（金额 ÷ 净值），取不到就归零并标 `_dataMissing`。
 *
 * 只改行字段、不刷新视图：`previewData` 属于向导，刷新由调用方决定（抽屉改的是
 * 父级传进来的行对象，批量入口改完自己刷一次）。
 */
export async function fillNavForRows(rows: PreviewRow[]): Promise<void> {
  const needed = rows.filter(
    row =>
      row.type === "fund" &&
      row.symbol &&
      row.symbol !== "__CASH__" &&
      row.trade_date &&
      // 没有金额就除不出份额（旧实现会算出 NaN 静默写进表格）
      Number(row.amount) > 0 &&
      (!row.price || !row.quantity || row.price === 0)
  );
  if (!needed.length) return;

  // 按**交易日**分组，收集唯一的 symbol（确认日净值是 T+1，见 nav_fill 口径）
  const dateGroups: Record<string, string[]> = {};
  needed.forEach(row => {
    const dt = row.trade_date;
    if (!dt) return;
    if (!dateGroups[dt]) dateGroups[dt] = [];
    if (!dateGroups[dt].includes(row.symbol)) dateGroups[dt].push(row.symbol);
  });

  for (const [date, symbols] of Object.entries(dateGroups)) {
    try {
      // 经 useNavCache：本地缓存优先，未命中再 JSONP 直连（#1133）
      const navMap = await navCache.getNavs(symbols, date);

      needed.forEach(row => {
        if (row.trade_date !== date || !symbols.includes(row.symbol)) return;
        const nav = navMap[row.symbol];
        if (nav && nav > 0) {
          row.price = nav;
          // 修边口径同 fetchAndFillFundNav：toFixed(4) 后 parseFloat，
          // 避免长浮点直接进表格
          row.quantity = parseFloat((row.amount / nav).toFixed(4));
          row.is_calculated = true;
        } else {
          row.price = 0;
          row.is_calculated = false;
          row._dataMissing = true;
        }
      });
    } catch {
      // 静默失败，不影响补码本身
    }
  }
}
