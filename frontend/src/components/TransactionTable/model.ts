/**
 * 交易流水表的**行结构与展示口径**（#2712）。
 *
 * 从 `index.vue` 拆出（`scripts/check_vue_size.mjs` 的 400 行门禁）：数据结构、
 * 日期口径、排序键、类型着色都属于「口径」，与 el-table 骨架无关；抽成纯 TS 还能被
 * 单测直接覆盖，不必挂载组件。
 */
import type {
  ConversionMeta,
  TransactionDetail,
  TransferMeta
} from "@/api/transactions";
import { txnTypeLabel, type DividendMode } from "@/constants";
import { formatDate } from "@/utils/date";

/**
 * 交易行（三端容器的最大公约数）。容器负责把各自接口返回映射到本结构：
 * - 详情页 / 资产流水页 `TransactionRecord`：字段同名，可直接传；
 * - 账本 Tab `LedgerTxnRow` / 持仓抽屉行：`txn_type` → `type`。
 */
export interface TransactionRow {
  id: number;
  /** 交易类型：buy/sell/dividend/dividend_reinvest/deposit/withdraw/split */
  type: string;
  /**
   * 展示类型（设计 §3.4）：转换腿 = `convert`，其余等于 `type`。
   *
   * 为什么展示不能只看 `type`：转换落库是 sell+buy，按 `type` 展示会在流水里
   * 出现两条「卖出 / 买入」，用户对账时以为又申购了一笔。后端已算好并下发，
   * 前端类型标签 / 颜色 / 图标只认它。
   */
  display_type?: string | null;
  /** 转换腿的组信息；非转换腿为 null */
  conversion?: ConversionMeta | null;
  /** 转托管腿的组信息；非转托管腿为 null */
  transfer?: TransferMeta | null;
  /** 分红方式（仅 dividend 行）；非分红为 null */
  dividend_mode?: DividendMode | null;
  /** 配对再投买入的净值（元）/ 份额（份）；非再投为 null */
  reinvest_nav?: number | null;
  reinvest_shares?: number | null;
  /**
   * 折叠后的转托管组信息（`foldTransferGroups` 生成，仅合成行有）：
   * 同组两腿被折成一行后，行本体保留转出腿的字段，组信息挂这里。
   */
  transfer_group?: TransferGroupInfo | null;
  trade_date?: string | null;
  confirm_date?: string | null;
  price?: number | null;
  quantity?: number | null;
  amount?: number | null;
  fee?: number | null;
  asset_type?: string | null;
  position_name?: string;
  symbol?: string;
  account_name?: string;
  /** 账户 ID：非空时账户名可点击跳转账户详情（/asset/ledgers/:id）；
      空 = 未归档（如探市录入），保持纯文本——那里没有落点，链过去是坏的 */
  ledger_id?: number | null;
  /** 关联持仓 id；`null` = 无关联持仓（资金流水或历史孤儿流水） */
  position_id?: number | null;
  /**
   * 持仓状态（后端下发，`held` / `cleared` / `account`）。
   *
   * ⚠️ **不要退回「按 `position_id === null` 推断」**：那条判据在 #2343「清仓不删行」
   * 之后已经失效——已清仓的持仓行保留（`ownership_status='cleared'`），流水
   * `position_id` 依然有值，按 null 判会让「已清仓」胶囊几乎永不出现。
   * 判据的单一真相源在后端（`txn_name_resolver.resolve_transaction_position_states`）。
   */
  position_state?: string | null;
  /** 交易状态（success / failed / cancelled / pending）：资产流水页的状态列 */
  status?: string | null;
  /** 备注：资产流水页的备注列 */
  notes?: string | null;
}

/**
 * 持仓状态四态（含「字段缺失」）。
 *
 * 第四态 `unknown` 存在的理由与 #2786 的 `in_portfolio` 一样：**缺失不等于某个值**。
 * 旧缓存 / 未升级接口的行没有 `position_state`，此时既不能说「还持有」也不能说
 * 「已清仓」——按 `position_id` 猜出来的 `cleared` 在 #2343 之后几乎全是假阴性，
 * 猜 `held` 又会把历史孤儿流水说成「持仓还在」。只加一枚安静胶囊，宁可不显示。
 */
export type PositionState = "held" | "cleared" | "account" | "unknown";

const POSITION_STATES: readonly PositionState[] = [
  "held",
  "cleared",
  "account"
];

/** 持仓状态：读后端下发值；缺失 → `unknown`（不猜，见 `PositionState` 注释） */
export function positionStateOf(row: TransactionRow): PositionState {
  const raw = row.position_state;
  if (!raw) return "unknown";
  return POSITION_STATES.includes(raw as PositionState)
    ? (raw as PositionState)
    : "unknown";
}

/** 内部标识（`__CASH__` / `_CASH_` 等）：写进库里当占位，不该出现在界面上 */
export function isInternalSymbol(symbol?: string | null): boolean {
  return typeof symbol === "string" && symbol.startsWith("_");
}

/**
 * 资产代码位要不要显示、显示什么。
 *
 * 返回 `null` = 这一行没有可展示的代码，**代码位整段不渲染**（而不是印 `# --`）：
 * - 内部标识（`__CASH__` 等占位码）：写进库里是为了对齐字段，不该出现在界面上；
 * - 资金流水（存入 / 取出）：本来就没有代码，`# --` 只是把空缺画出来。
 *
 * 资金流水另由 `isAccountLevel` 给出「资金流水」这枚弱化文字，语义不靠代码位承担。
 */
export function assetCodeText(row: TransactionRow): string | null {
  if (isInternalSymbol(row.symbol)) return null;
  if (positionStateOf(row) === "account") return null;
  const code = (row.symbol ?? "").trim();
  return code || null;
}

/** 账户级流水（存入 / 取出）：没有持仓，名称旁标「资金流水」而不是「已清仓」 */
export function isAccountLevel(row: TransactionRow): boolean {
  return positionStateOf(row) === "account";
}

/** 状态列的视觉声量（设计 §三：成功是常态，常态不染色） */
export type StatusTone = "silent" | "danger" | "warning" | "outline";

/**
 * 状态 → 声量。**默认静默**，只有异常态才着色。
 *
 * 为什么不是直接复用 el-tag 的语义色：`success` 默认给绿底标签，一屏 20 行就是 20 枚
 * 绿色徽章，注意力会被从金额上拽走。这里把「常态」压到纯文字，异常态才配底色。
 */
export function statusTone(status?: string | null): StatusTone {
  if (status === "failed") return "danger";
  if (status === "pending") return "warning";
  if (status === "cancelled") return "outline";
  return "silent";
}

/** 已清仓胶囊的悬浮说明：胶囊只说「它清仓了」，为什么保留要在这里讲清 */
export const CLEARED_BADGE_TITLE = "持仓已清仓或被合并，流水与金额保留";

/**
 * 展开详情的三态（容器持有）。
 *
 * 三态分开的理由：`data === null` 既可能是「还没取」，也可能是「取失败了」——
 * 合成一个 `detail | null` 会让面板在失败时永远显示「正在读取」，用户以为卡住了。
 */
export interface TransactionDetailState {
  loading: boolean;
  data: TransactionDetail | null;
  /** 取失败的原因（已转成界面可读的一句话）；成功为 `null` */
  error: string | null;
}

/** 类型着色：买入/存入 = 涨红，卖出/取出 = 跌绿，分红等中性 = info */
export function typeClass(type: string): string {
  if (type === "buy" || type === "deposit") return "txn-type--rise";
  if (type === "sell" || type === "withdraw") return "txn-type--fall";
  return "txn-type--info";
}

/** 展示类型（设计 §3.4）：后端已算好 `display_type`，旧接口缺失时退回 `type`。 */
export function displayTypeOf(row: TransactionRow): string {
  return row.display_type || row.type;
}

/** 是否转换腿（含退款腿）。 */
export function isConversionRow(row: TransactionRow): boolean {
  return displayTypeOf(row) === "convert" || Boolean(row.conversion?.role);
}

/** 是否转托管腿（转出 / 转入；折叠合成行不在此列——它带 `transfer_group`）。 */
export function isTransferRow(row: TransactionRow): boolean {
  return displayTypeOf(row) === "transfer" || Boolean(row.transfer?.role);
}

/** 折叠后的转托管组（`foldTransferGroups` 的合成行载荷） */
export interface TransferGroupInfo {
  group_no: string;
  /** 场所方向，如 `OTC->EXCHANGE` */
  direction: string;
  quantity: number;
  from_symbol: string;
  to_symbol: string;
}

/**
 * 转托管腿 / 折叠行的方向文案。
 *
 * 两腿同日同额反向，若按落库类型展示就是一条「卖出」+ 一条「买入」——正是
 * 用户对账时最困惑的形态（转换腿当初的同款问题，设计 §4 判据「列表 1 行」）。
 */
export function transferRoleLabel(row: TransactionRow): string {
  if (row.transfer_group) return "转托管";
  switch (row.transfer?.role) {
    case "out":
      return "转托管转出";
    case "in":
      return "转托管转入";
    default:
      return "转托管";
  }
}

/**
 * 折叠同组转托管腿：同页内齐了两条腿（out + in）的组折成一行，
 * 行本体取转出腿（日期 / 金额 / 费用都在它上面），组信息挂 `transfer_group`。
 *
 * 只折「凑齐两条腿」的组：分页边界上单腿过页时保持腿形态展示（有角色标签，
 * 不会读成真实买卖），翻页凑齐后自然折上。原行顺序保留——折行出现在
 * 转出腿原本的位置。
 */
export function foldTransferGroups(rows: TransactionRow[]): TransactionRow[] {
  const groups = new Map<string, TransactionRow[]>();
  for (const r of rows) {
    const no = r.transfer?.group_no;
    if (no && (r.transfer?.role === "out" || r.transfer?.role === "in")) {
      const list = groups.get(no);
      if (list) list.push(r);
      else groups.set(no, [r]);
    }
  }
  const foldedOf = new Map<string, TransactionRow>();
  for (const [no, list] of groups) {
    if (list.length < 2) continue;
    const out = list.find(r => r.transfer?.role === "out") ?? list[0];
    const inn = list.find(r => r.transfer?.role === "in");
    foldedOf.set(no, {
      ...out,
      transfer_group: {
        group_no: no,
        direction: out.transfer?.direction ?? "",
        quantity: out.quantity ?? inn?.quantity ?? 0,
        from_symbol: out.symbol ?? "",
        to_symbol: inn?.symbol ?? out.transfer?.peer_symbol ?? ""
      }
    });
  }
  const emitted = new Set<string>();
  const result: TransactionRow[] = [];
  for (const r of rows) {
    const no = r.transfer?.group_no;
    if (no && foldedOf.has(no)) {
      if (!emitted.has(no)) {
        result.push(foldedOf.get(no)!);
        emitted.add(no);
      }
      continue;
    }
    result.push(r);
  }
  return result;
}

/**
 * 转换腿的方向文案。
 *
 * 为什么不用笼统的「转换」：一次转换有转出 / 转入两条腿（可能还有退款），
 * 用户对账时要能一眼看出「这笔钱从哪只基金走、到哪只基金去」。笼统标「转换」
 * 会让两条同组流水看起来完全一样，反而更难核。
 */
export function conversionRoleLabel(row: TransactionRow): string {
  switch (row.conversion?.role) {
    case "out":
      return "转换转出";
    case "in":
      return "转换转入";
    case "refund":
      return "转换退款";
    default:
      return "转换";
  }
}

/** 类型标签：转换 / 转托管按角色显示，其余走全站唯一的 TXN_TYPE_LABELS。 */
export function typeLabelOf(row: TransactionRow): string {
  if (row.transfer_group || isTransferRow(row)) return transferRoleLabel(row);
  if (isConversionRow(row)) return conversionRoleLabel(row);
  return txnTypeLabel(row.type) || row.type;
}

/** 类型着色：转换 / 转托管是内部划转，没有涨跌语义，一律中性色（设计 §6.6）。 */
export function typeClassOf(row: TransactionRow): string {
  if (isConversionRow(row) || row.transfer_group || isTransferRow(row)) {
    return "txn-type--info";
  }
  return typeClass(row.type);
}

/**
 * 这一行是不是「可以定位到清仓轮次」的卖出笔——交易流水页「所属轮次」入口的判据。
 *
 * 三条同时成立才给入口：
 * - **用 DB 的 `type` 判，不用 `display_type`**：转换转出在界面上叫「转换」，
 *   但在清仓周期里它就是一条卖出 leg（后端 `_aggregate` 只认 `txn_type == 'sell'`）。
 *   按展示类型判会让这些行拿不到入口，而它们的轮次恰恰点得开。
 * - 必须有代码：没有代码就没有身份键，无从反查。
 * - 内部占位码（`_CASH_` 等）不算：它们不参与周期分组，点了必然「未找到」。
 *
 * 买入笔**不给**入口：还没卖过的持仓在清仓口径里没有轮次，点进去只能得到
 * 「未归入任何轮次」——把「没这回事」做成一个可点的按钮是假承诺。
 */
export function isSellRow(row: TransactionRow): boolean {
  if (row.type !== "sell") return false;
  if (isInternalSymbol(row.symbol)) return false;
  return Boolean((row.symbol ?? "").trim());
}

/**
 * 转托管行（腿或折叠行）的编辑置灰原因；空串 = 不涉及转托管、可编辑。
 *
 * 两腿是同一事实的两半（成本平移），单腿改价 / 改份额会把配对撕开——
 * 转出腿少了 1 份、转入腿还是 390 份，对账时两边都对不上。
 */
export function transferEditBlockedReason(row: TransactionRow): string {
  if (row.transfer_group || isTransferRow(row)) {
    return "转托管是成组流水（两腿同组），不支持单腿编辑";
  }
  return "";
}

/**
 * 日期口径：交易日优先、确认日兜底，**一律格式化成 `YYYY-MM-DD`**。
 *
 * 为什么不能直接印接口值（#2712）：`Transaction.trade_date` 是 DateTime，账本 / 持仓
 * 两个出口曾经 `.isoformat()`，屏幕上就出现 `2026-06-03T00:00:00`；而资产流水页那份
 * 接口早就 `strftime` 过，同一批流水在两张表里长得不一样。后端已统一（`iso_date_only`），
 * 这里再兜一层——格式化是展示层的事，不能指望每个出口都记得。
 */
export function formatTradeDate(row: TransactionRow): string {
  return formatDate(row.trade_date || row.confirm_date || "");
}

/**
 * 客户端排序口径：与后端 `COALESCE(trade_date, confirm_date) DESC, id DESC` 对齐。
 *
 * el-table 默认拿列的 `prop`（`trade_date`）原始值比较，**只有确认日的行**会被当成空值
 * 沉到末尾，与后端列表顺序相反；用户点开账本 Tab 翻页时看到的就是「顺序对不上」。
 * `sort-method` 收到整行，所以这里比较「有效交易日」，与展示列同一口径。
 * 值都是 `YYYY-MM-DD`，字典序即时间序，不必转 Date。
 */
export function compareTradeDate(a: TransactionRow, b: TransactionRow): number {
  const left = a.trade_date || a.confirm_date || "";
  const right = b.trade_date || b.confirm_date || "";
  if (left === right) return 0;
  return left < right ? -1 : 1;
}

/**
 * 系统迁移产生的「占位备注」解析。
 *
 * 历史数据里有一类备注是迁移脚本盖的章，长这样：
 * `货基持仓迁移为孤儿流水（L3，2026-08-14）`。用户完全读不懂——`L3` 是内部迁移批次级别，
 * 日期是那次迁移的锚定日。这类备注必须「存储层不动、展示层转译」（见 worktree 约束）：
 * 这里只解析，**绝不写回** notes 字段。
 *
 * 解析结果：
 * - `isMigration`：是否命中迁移标记；
 * - `displayText`：去掉括号后的「人话」——迁移类把 `货基持仓迁移为孤儿流水` 转成
 *   `系统迁移货基持仓时自动生成的记录`，普通备注原样返回；
 * - `batchLevel` / `batchDate`：内部批次与日期，**只在徽标 tooltip 里出现**，不当作正文。
 *
 * 健壮性：括号用全角/半角都认，分隔逗号 `，`/`,` 都认；正文即使偶有多余空格也能容。
 * 没命中迁移形态时 `isMigration=false`，`displayText` 退回原始备注——绝不吞掉用户自己的备注。
 */
export interface MigrationNote {
  isMigration: boolean;
  displayText: string;
  batchLevel?: string;
  batchDate?: string;
}

const MIGRATION_NOTE_RE =
  /^(.*?)\s*[（(]\s*((?:L\d+\s*[，,]?\s*)?\d{4}-\d{2}-\d{2})\s*[）)]\s*$/;

const MIGRATION_LEAD_HUMAN: Record<string, string> = {
  货基持仓迁移为孤儿流水: "系统迁移货基持仓时自动生成的记录"
};

export function parseMigrationNote(raw?: string | null): MigrationNote {
  const text = (raw ?? "").trim();
  if (!text) return { isMigration: false, displayText: "" };

  const m = MIGRATION_NOTE_RE.exec(text);
  if (!m) return { isMigration: false, displayText: text };

  const lead = m[1].trim();
  const inner = m[2];
  const levelMatch = inner.match(/L\d+/);
  const dateMatch = inner.match(/\d{4}-\d{2}-\d{2}/);
  const displayText =
    MIGRATION_LEAD_HUMAN[lead] ?? (lead || "系统迁移产生的占位记录");

  return {
    isMigration: true,
    displayText,
    batchLevel: levelMatch ? levelMatch[0] : undefined,
    batchDate: dateMatch ? dateMatch[0] : undefined
  };
}
