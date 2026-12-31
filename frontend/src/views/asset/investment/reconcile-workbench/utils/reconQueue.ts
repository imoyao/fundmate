/**
 * 对账中心「7 个后端域 → 一条用户待办队列」的映射层（2026-11-07 新增）。
 *
 * ## 为什么要这一层
 * 旧页面把 A~G 七个扫描器各开一个 tab，用户得先学会「域 F 是什么」才能找到自己要处理的
 * 记录。`domainTabs.ts` 是**后端视角**的目录，不是任务清单。本文件把七种异构数据收敛成
 * 同一种 `ReconQueueItem`：用户只看「哪笔、缺什么、现在能做什么」。
 *
 * ## 边界（务必遵守）
 * - **纯函数**：不依赖 Vue、不发请求、不改原对象；输入来自 `useWorkbenchDomains` 的快照。
 * - **不新增业务判据**：`state` 只翻译后端已给出的 `fixable` / `block_reason` / `status`，
 *   前端不自行判断「能不能修」。归属判定一律以后端为准（`api/reconciliation.ts` 注释）。
 * - **payload 原样透传**：队列项只带展示字段 + 原始对象引用，点击动作由页面层分发到
 *   既有弹窗 / composable，本层绝不触发写操作。
 * - **条数口径**：`count` 是这一项涉及的**记录条数**，不是分组数；分段计数
 *   （`countBySegment`）与确认处理范围（`batchableItems`）同源，不各数一遍。
 */

import type {
  DiscrepancyItem,
  DanglingRefGroup,
  DanglingRefList,
  DividendEvidenceItem,
  DividendTaxPendingItem,
  GhostDuplicateGroupItem,
  GhostDuplicateIgnore,
  OrphanLedgerGroup,
  OrphanLedgerList,
  SettleClearedHistoryItem,
  ShareIntegrityItem
} from "@/api/reconciliation";
import type { ReconciliationItem } from "@/api/eaccount";
import { centsToYuan } from "@/utils/currency";
import { formatDate } from "@/utils/date";
import { isRebuildOnlyDiscrepancy, rebuildCoveredKeys } from "./rebuildOnly";
import type { WorkbenchDomainKey } from "../constants/domainTabs";
import {
  DOMAIN_SOURCE_LABEL,
  DOMAIN_TO_TASK,
  QUEUE_STATE_ORDER,
  type ReconQueueSegment,
  type ReconQueueState,
  type ReconTaskKey
} from "../constants/reconTasks";
import {
  reconAccountName,
  reconQueueTitle,
  reconBatchLabel,
  reconCount,
  reconGroupTitle,
  reconLedgerName,
  reconMoney,
  reconMoneyPhrase,
  reconQuantity,
  reconRecordRef,
  reconTradeDate,
  reconTxnType
} from "./reconDisplay";
import {
  CASH_SYMBOL_HINT,
  DISC_COLUMN_LABELS,
  discrepancyIssue,
  specialSymbolLabel
} from "./reconLabels";
import {
  DANGLING_ACTION_LABEL,
  DANGLING_STAGES,
  bucketByStage,
  unownedStageCopy,
  type DanglingStage
} from "./danglingRefEnrichScope";

/**
 * 域 F 按阶段聚合后的载荷：执行区（ReconItemAction）按 `stage` 分支给主动作，
 * 阶段面板按 `groups` 逐组列出。单组执行区也复用它（只含一组的 groups），
 * 同一份数据只有这一个形状（design.md「一个数据只有一个可用入口」）。
 */
export interface DanglingStagePayload {
  kind: "danglingStage";
  stage: DanglingStage;
  groups: DanglingRefGroup[];
}

/** 队列项对应的原始数据类型，供页面层分发动作（不做 any 透传） */
export type ReconQueuePayload =
  | { kind: "discrepancy"; row: DiscrepancyItem }
  | { kind: "eaccount"; row: ReconciliationItem }
  | { kind: "ghost"; row: GhostDuplicateGroupItem }
  | { kind: "ghostIgnored"; row: GhostDuplicateIgnore }
  | { kind: "tax"; row: DividendTaxPendingItem }
  | { kind: "dividend"; row: DividendEvidenceItem }
  | { kind: "share"; row: ShareIntegrityItem }
  | DanglingStagePayload
  | { kind: "orphan"; row: OrphanLedgerGroup }
  /** 已补建的已清仓持仓（#3962）：不是待办，是「已处理」段里的撤销入口 */
  | { kind: "settleCleared"; row: SettleClearedHistoryItem };

/** 一条「用户要处理的事」。所有展示字段都已翻译成中文，不含任何内部存储码。 */
export interface ReconQueueItem {
  /** 稳定键（同一份数据重复构建必须一致，供 :key 与批量选中） */
  id: string;
  task: ReconTaskKey;
  state: ReconQueueState;
  /** 来源域只作小标签，不参与导航与排序 */
  sourceDomain: WorkbenchDomainKey;
  /** 来源小标签文案；多数域取 DOMAIN_SOURCE_LABEL，个别（如分红证据）覆盖为更准的语义 */
  sourceLabel: string;
  /** 主标题：用户能认出的实体（标的代码 / 账户名 / 标的名称） */
  title: string;
  /**
   * 产品身份（仅产品类待办填写）：供卡片统一走 ProductDisplay 渲染。
   * title 仍保留（searchText / 抽屉标题 / 无产品身份的域照旧），两者不冲突。
   */
  productName?: string;
  productSymbol?: string;
  /** 分红证据项：本次会话是否重算过（有 log id 可撤销）。构建时标一次，渲染层只读 */
  undoable?: boolean;
  /** 完整口径（仅确需展开说明的域填）：卡片只显示短句，hover 问号看这条 */
  tip?: string;
  /** 一句话说清「这批是什么、缺什么」 */
  summary: string;
  /** 已翻译的辅助事实，通常 4 条以内；同产品多持仓时补账户/账本标识可多 1 条 */
  facts: string[];
  /** 涉及记录条数（不是分组数） */
  count: number;
  /** 主行动按钮文案（动词 + 名词，design.md:1085） */
  actionLabel: string;
  /** 状态原因：为什么现在不能直接处理 */
  stateReason: string;
  /**
   * stateReason 该在哪一层显示（2026-12-21 评审稿 §2.2 收口）。
   * - `both`：卡片底部与抽屉都显示（done/ignored 状态、各域特有的「为什么现在不能处理」）
   * - `drawer`：只在抽屉显示——专指三处 judge 态的通用行动指引
   *   （「对着交割单/快照/流水核一下」）。筛选条已说清这类问题是什么，
   *   每张卡片再印一遍「对着X核一下」是零信息密度的重复。
   * 判据只在此处标注一次，渲染层只读，不在组件里按 task 重新决策。
   */
  stateReasonScope: "drawer" | "both";
  /** 导入批次 id，供批次筛选；无批次概念的域为 null */
  batchId: number | null;
  /** 搜索串（标题 + 摘要 + 事实拼起来的小写文本） */
  searchText: string;
  payload: ReconQueuePayload;
}

export interface ReconQueueSource {
  discrepancies: DiscrepancyItem[];
  eItems: ReconciliationItem[];
  ghostGroups: GhostDuplicateGroupItem[];
  ghostIgnored: GhostDuplicateIgnore[];
  taxItems: DividendTaxPendingItem[];
  /** 分红记账证据缺口（2026-12-21 并入队列）：按 remedy.action 分 supplement/repair */
  dividendEvidence?: DividendEvidenceItem[];
  /** 份额被流水反证（2026-12-22 由首屏折叠面板并入队列）：账上份额与流水净额不自洽 */
  shareIntegrity?: ShareIntegrityItem[];
  /** 本次会话已重算过、可撤销的持仓 id（会话内 log id，不进纯函数构建） */
  dividendRecomputeLogIds?: number[];
  dangling: DanglingRefList | null;
  orphan: OrphanLedgerList | null;
  /** 已补建的已清仓持仓历史（#3962 / 2026-12-31 并入「已处理」分段） */
  settleHistory?: SettleClearedHistoryItem[];
}

function finish(
  item: Omit<
    ReconQueueItem,
    "searchText" | "sourceLabel" | "stateReasonScope"
  > & {
    stateReasonScope?: ReconQueueItem["stateReasonScope"];
    /** 个别项（如分红证据）的语义标签与所属域默认标签不同，显式覆盖 */
    sourceLabel?: string;
  }
): ReconQueueItem {
  const sourceLabel =
    item.sourceLabel ?? DOMAIN_SOURCE_LABEL[item.sourceDomain];
  return {
    ...item,
    // 默认 both：只有三处 judge 态通用指引显式传 drawer（见下方调用点注释）
    stateReasonScope: item.stateReasonScope ?? "both",
    sourceLabel,
    searchText: [item.title, item.summary, ...item.facts, sourceLabel]
      .join(" ")
      .toLowerCase()
  };
}

/* ── 域 B / C：持仓快照差异、导入后孤儿持仓 ───────────────────────────── */

function discrepancyItem(row: DiscrepancyItem): ReconQueueItem {
  const domain = (row.domain === "C" ? "C" : "B") as WorkbenchDomainKey;
  const issue = discrepancyIssue(row.discrepancy_type);
  const done = row.status !== "pending";
  const isCash = specialSymbolLabel(row.symbol) !== null;
  return finish({
    id: `disc-${row.id}`,
    task: DOMAIN_TO_TASK[domain],
    state: done ? "done" : "judge",
    sourceDomain: domain,
    title: reconQueueTitle(row.symbol, row.display_name),
    // 正文只说「哪里对不上」；下一步提示由 stateReason 在底部说一次（截图反馈：两句重复）
    summary: done
      ? "这条差异已经处理过了。"
      : domain === "C"
        ? "账上有这笔持仓，却找不到对应的交易流水。"
        : `${issue}。`,
    facts: [
      isCash ? CASH_SYMBOL_HINT : "",
      row.expected_value !== null
        ? `${DISC_COLUMN_LABELS.expected} ${reconQuantity(row.expected_value)}`
        : "",
      row.actual_value !== null
        ? `${DISC_COLUMN_LABELS.actual} ${reconQuantity(row.actual_value)}`
        : "",
      row.diff !== null
        ? `${DISC_COLUMN_LABELS.diff} ${reconQuantity(row.diff)}`
        : ""
    ].filter(Boolean),
    count: 1,
    actionLabel: done ? "查看记录" : "核对并处理",
    stateReason: done ? "已处理" : "对着交割单核对一下，再决定按哪边记",
    // judge 态的「对着X核一下」是通用指引，只在抽屉出现（评审稿 §2.2）
    stateReasonScope: done ? "both" : "drawer",
    batchId: null,
    payload: { kind: "discrepancy", row }
  });
}

/* ── 域 A：E账户官方快照 vs 渠道持仓 ─────────────────────────────────── */

function eaccountItem(row: ReconciliationItem): ReconQueueItem {
  const done = row.status !== "pending";
  const name = row.name?.trim();
  return finish({
    id: `eacc-${row.record_id}`,
    task: "verify",
    state: done ? "done" : "judge",
    sourceDomain: "A",
    title: reconQueueTitle(row.symbol, name),
    summary: done
      ? "这条 E账户记录已经核对过了。"
      : "E账户官方快照与账本里的份额不一致。",
    facts: [
      `E账户 ${reconQuantity(row.eaccount_quantity)}`,
      `账本 ${reconQuantity(row.system_quantity)}`,
      `差额 ${reconQuantity(row.diff)}`
    ].filter(Boolean),
    count: 1,
    actionLabel: done ? "查看记录" : "核对并归因",
    stateReason: done ? "已处理" : "对着快照核一下，看以哪个为准",
    stateReasonScope: done ? "both" : "drawer",
    batchId: null,
    payload: { kind: "eaccount", row }
  });
}

/* ── 域 D：跨账本疑似重复 ───────────────────────────────────────────── */

function ghostItem(row: GhostDuplicateGroupItem): ReconQueueItem {
  const names = [...new Set(row.ledger_names.filter(Boolean))].join("、");
  const isCash = specialSymbolLabel(row.symbol) !== null;
  return finish({
    id: `ghost-${row.fingerprint}`,
    task: "verify",
    state: "judge",
    sourceDomain: "D",
    title: reconQueueTitle(row.symbol, row.display_name),
    summary: `同一笔${reconTxnType(row.txn_type)}疑似在 ${row.count} 个账本里各记了一次。`,
    facts: [
      isCash ? CASH_SYMBOL_HINT : "",
      reconTradeDate(row.confirm_date),
      reconMoneyPhrase(row.amount_yuan),
      names ? `涉及账本 ${names}` : ""
    ].filter(Boolean),
    count: row.count,
    actionLabel: "核对重复交易",
    stateReason: "对着流水核一下，看留哪一份",
    stateReasonScope: "drawer",
    batchId: null,
    payload: { kind: "ghost", row }
  });
}

function ghostIgnoredItem(row: GhostDuplicateIgnore): ReconQueueItem {
  const isCash = specialSymbolLabel(row.symbol) !== null;
  return finish({
    id: `ghost-ignored-${row.id}`,
    task: "verify",
    state: "done",
    sourceDomain: "D",
    // 忽略快照可能 symbol 为 null：reconQueueTitle 统一给出可执行的降级文案
    title: reconQueueTitle(row.symbol, row.display_name),
    summary: "这组重复交易已被忽略，可以撤销后重新核对。",
    facts: [
      isCash ? CASH_SYMBOL_HINT : "",
      row.confirm_date ? reconTradeDate(row.confirm_date) : "",
      row.amount_yuan !== null ? reconMoneyPhrase(row.amount_yuan) : ""
    ].filter(Boolean),
    count: 1,
    actionLabel: "撤销忽略",
    stateReason: "已忽略",
    batchId: null,
    payload: { kind: "ghostIgnored", row }
  });
}

/* ── 域 E：分红未记扣税 ─────────────────────────────────────────────── */

function taxItem(row: DividendTaxPendingItem): ReconQueueItem {
  const needRecord = row.status === "待核对";
  const isCash = specialSymbolLabel(row.symbol) !== null;
  return finish({
    id: `tax-${row.symbol}-${row.dividend_on ?? row.year}`,
    task: "supplement",
    // 税额取决于买入批次的持股期，后端不推算，一律需要用户对照交割单判断
    state: "judge",
    sourceDomain: "E",
    title: reconQueueTitle(row.symbol, row.name),
    summary: needRecord
      ? "已卖出，账里还没配这笔红利税。"
      : "已记扣税超过红利税上限，可能记错品种。",
    facts: [
      isCash ? CASH_SYMBOL_HINT : "",
      reconTradeDate(row.dividend_on),
      `税前分红 ${reconMoney(centsToYuan(row.dividend_cents))}`,
      row.tax_cents > 0
        ? `已记税 ${reconMoney(centsToYuan(row.tax_cents))}`
        : "",
      row.account_name ? `账户 ${reconAccountName(row.account_name)}` : ""
    ].filter(Boolean),
    count: 1,
    actionLabel: needRecord ? "补记这笔税" : "核对已记税额",
    stateReason: "税率取决于买入批次的持股期，需要对照交割单",
    batchId: null,
    payload: { kind: "tax", row }
  });
}

/* ── 分红记账证据缺口（2026-12-21 并入队列） ─────────────────────────────
 * 原独立面板 DividendBuyEvidencePanel 的折叠条 + 原地展开，改为一条普通待办。
 * remedy.action 决定归属：add_buy_flow → supplement（补记缺漏），
 * recompute / manual_review → repair（修正数据）。两类现有任务装得下，不新开第四类。
 * 完整流水不进卡片（几十笔会成墙），点开抽屉看（ReconInvestmentTrail）。 */
function dividendEvidenceItem(
  row: DividendEvidenceItem,
  recomputeLogIds: number[] = []
): ReconQueueItem {
  const needBuyFlow = row.remedy.action === "add_buy_flow";
  const fillShares = row.remedy.action === "fill_buy_shares";
  const manualReview = row.remedy.action === "manual_review";
  return finish({
    id: `dividend-${row.position_id}`,
    task: needBuyFlow || fillShares ? "supplement" : "repair",
    state: "judge",
    sourceDomain: "E",
    // E 域默认标签是「分红扣税」，与本项语义（分红记账证据缺口）不同，显式覆盖
    sourceLabel: "分红记账证据",
    title: reconGroupTitle(row.symbol, row.name),
    productName: row.name,
    productSymbol: row.symbol,
    undoable: recomputeLogIds.includes(row.position_id),
    tip: fillShares
      ? "买入记录里最早一笔早于首笔分红，但这些买入没记数量/份额（或带份额买入晚于首笔分红），系统没法按除息日份额核验分红金额。请到「投资轨迹」给历史买入补上数量（份额），再回来核对。"
      : manualReview
        ? "有分红记在第一笔买入之前，但没有可自动重算的现金分红流水（可能是红利税、红利再投或送股等），需要人工核对；请对照交割单到投资轨迹逐笔核对，必要时手工修正。"
        : needBuyFlow
          ? "分红只在能确认「什么时候买入」时才记：没有带份额的买入流水（只有卖出不算），没法判断该不该记、该按多少份额算。先补买入流水，再回来按真实持有重算。"
          : "分红只在能确认「什么时候买入」时才记：这笔分红早于首笔买入，建仓前的分红不该记。系统可按真实持有重算：清除错记的分红后按正确份额重记。",
    summary: fillShares
      ? "有买入记录，但缺数量/份额。"
      : needBuyFlow
        ? "有分红流水，却缺带份额的买入流水。"
        : manualReview
          ? ""
          : "分红记在建仓前，不该记。",
    facts: [
      reconCount(row.dividend_count, "笔分红"),
      `首笔分红 ${reconTradeDate(row.first_dividend_date)}`,
      row.first_buy_date
        ? `首笔买入 ${reconTradeDate(row.first_buy_date)}`
        : "没有买入流水"
    ],
    count: row.dividend_count,
    actionLabel: fillShares
      ? "补买入数量"
      : needBuyFlow
        ? "补买入流水"
        : manualReview
          ? "核对分红流水"
          : "重算分红",
    stateReason: fillShares
      ? "给历史买入补上数量/份额"
      : needBuyFlow
        ? "先把买入流水补进交易记录"
        : manualReview
          ? "需要手工核对"
          : "按真实持有重算这笔分红",
    stateReasonScope: "drawer",
    batchId: null,
    payload: { kind: "dividend", row }
  });
}

/* ── 份额被流水反证（#3135）：账上份额与流水净额不自洽 ─────────────────────
 *
 * 2026-12-22 从首屏「还有 N 只持仓份额与流水对不上」折叠面板并入队列
 * （用户：「收到下面的队列里」）。判据仍在后端 `position_share_audit.scan_disproved_shares`，
 * 本层只翻译：账上份额 vs 按流水派生份额的差额，本身不是「能不能修」的判断。
 *
 * 真库实测 16 条全是 `oversold_cleared`（已清仓、流水仍欠份额），与域 B 的
 * **待处理**差异零重叠（11 只同在域 B 但都是 cleared）——并进队列不会造出重复条目。
 * 2026-11-16 起后端一律不给「按流水一键重算」（净额 ≤ 0 时缺腿与真清仓无法区分），
 * 故这里对所有 flow_state 都只给「去核对流水」，清仓动作只留给显式声明过的人为确认。
 */
const SHARE_FLOW_SUMMARY: Record<ShareIntegrityItem["flow_state"], string> = {
  oversold: "流水卖出多于买入，账上份额对不上。",
  netted_out: "按流水算份额已归零，账上却还有份额。",
  oversold_cleared: "账上已清仓，流水却仍欠份额（卖出多于买入）。"
};

const SHARE_FLOW_TIP: Record<ShareIntegrityItem["flow_state"], string> = {
  oversold:
    "系统不会按流水自动清仓：先核对流水，漏记的买入补上；若账单确认已经没有这只，点「按账单清仓」。",
  netted_out:
    "系统不会按流水自动清仓：先核对流水，漏记的买入补上、多记的卖出删掉；若账单确认已经没有这只，点「按账单清仓」。",
  oversold_cleared:
    "多半漏记了买入：到投资轨迹补上缺的买入；若是卖出记多了，删掉多记的卖出。"
};

/** 后端 remedy.hint 把「现象」与「建议」连成一段：首句直接外显（含具体份数），其余建议收进 hover */
function splitRemedyHint(hint: string): { brief: string; advice: string } {
  const text = (hint ?? "").trim();
  const end = text.indexOf("。");
  if (end === -1) return { brief: "", advice: text };
  return { brief: text.slice(0, end + 1), advice: text.slice(end + 1).trim() };
}

/** 后端话术仍按旧入口命名：指路改成本抽屉里的实际位置与按钮名 */
function rewriteShareAdvice(text: string): string {
  return text
    .replace(/系统不会照着流水替你清仓——/g, "系统不会按流水直接清仓：")
    .replace(/到「交易记录」/g, "到投资轨迹")
    .replace(/用「改成账单份额」把份额填 0/g, "点「按账单清仓」");
}

function shareIntegrityItem(row: ShareIntegrityItem): ReconQueueItem {
  const hasAdjustment = row.adjustment_txns.length > 0;
  const { brief, advice } = splitRemedyHint(row.remedy.hint);
  // 已清仓的短句带具体欠多少份（0.2 份），是用户要留住的外显信息；其余态用固定短句
  const summary =
    row.flow_state === "oversold_cleared" && !hasAdjustment && brief
      ? brief
      : SHARE_FLOW_SUMMARY[row.flow_state];
  const tip =
    rewriteShareAdvice(hasAdjustment ? row.remedy.hint : advice) ||
    SHARE_FLOW_TIP[row.flow_state];
  return finish({
    id: `share-${row.position_id}`,
    task: "verify",
    // 一律需人先看流水再决定：后端不给一键重算，前端也就不该出现「一键修」的假动作
    state: "judge",
    // 份额巡检不属于 A~G 七域；借 B（持仓快照一致性）做来源标签，sourceLabel 覆盖为更准的语义
    sourceDomain: "B",
    sourceLabel: "份额核对",
    title: reconGroupTitle(row.symbol, row.name),
    productName: row.name,
    productSymbol: row.symbol,
    tip,
    summary,
    facts: [
      hasAdjustment
        ? `含 ${reconCount(row.adjustment_txns.length, "笔对账补录")}`
        : "",
      `账上 ${reconQuantity(row.quantity_now)}`,
      `按流水 ${reconQuantity(row.quantity_if_recomputed)}`,
      `差 ${reconQuantity(row.diff)}`
    ].filter(Boolean),
    count: 1,
    actionLabel: hasAdjustment ? "去核对补录流水" : "去核对流水",
    stateReason: summary,
    // 卡片上 summary（含具体份数）已经说清现象，操作建议收在问号里
    stateReasonScope: "drawer",
    batchId: null,
    payload: { kind: "share", row }
  });
}

/* ── 域 F：悬空流水，按阶段聚合（漏斗，2026-11-13） ────────────────────
 *
 * 为什么不再是逐组一条：同一组数据在两个渲染点各出现一次、动作集还不一样
 * （队列给三个动作、域 F 面板多一个「删除」），用户看到的「下一步」取决于
 * 从哪个入口进来。现在队列只出**每阶段一条导航项**（点开进阶段面板），
 * 动作只存在于抽屉执行区（ReconItemAction）一个地方。
 * 阶段判据与动作名都取自 `danglingRefEnrichScope`，本层只做翻译不判据。
 */

/** 阶段 → 队列卡标题：说这批流水处在什么状态，不逐组点名标的 */
const DANGLING_STAGE_TITLE: Record<DanglingStage, string> = {
  fill: "缺标的代码的流水",
  unowned: "无持仓承接的流水",
  reattach: "可挂回的流水",
  mislink: "挂错标的的流水",
  rebuild: "待重建的流水"
};

/** 阶段 → 一句话说清「这批是什么、现在卡在哪」（与 DANGLING_ACTION_LABEL 同套阶段键） */
const DANGLING_STAGE_SUMMARY: Record<DanglingStage, string> = {
  fill: "这些交易挂在已删除的持仓上，而且没有标的代码，补上后才能判断归属。",
  unowned:
    "这些交易没有挂到任何持仓上，任何持仓视图里都看不到；按组补上标的、按流水重建或删除。",
  reattach: "这些交易挂在已删除的持仓上，系统已找到现存持仓，可以挂回去。",
  mislink:
    "这些交易挂在了别的标的的持仓上：份额和成本被算进了那只标的，它们自己的持仓反而没有记录。",
  rebuild:
    "这些交易挂在已删除的持仓上，但找不到它们对应的持仓记录，需要按流水重建。"
};

/** 阶段 → 为什么不能立刻动手（stateReason） */
const DANGLING_STAGE_REASON: Record<DanglingStage, string> = {
  fill: "缺标的代码，补齐后才能判断归属",
  unowned: "没有持仓承接：按组的字段与净额补字段、重建或删除",
  reattach: "系统已找到可挂回的持仓",
  mislink: "改挂会改流水归属，需你确认目标",
  rebuild: "流水完整，缺的是它对应的持仓行"
};

/**
 * 一个阶段一条队列项。`count` 是该阶段各组 `txn_count` 之和——保持和式
 * 不变量（design.md:858）：分诊卡条数 = 队列项 count 之和，聚合前后必须相等。
 * 阶段无组时调用方不调用本函数（空阶段不渲染，design.md「空阶段不渲染」）。
 */
export function danglingStageItem(
  stage: DanglingStage,
  groups: DanglingRefGroup[]
): ReconQueueItem {
  const count = danglingStageTxnCount(groups);
  // 阶段内各组批次一致才带批次筛选；跨批次聚合不带（否则筛选会丢掉一部分组，
  // 和「这一项代表全部该阶段流水」的口径自相矛盾）
  const batchIds = new Set(groups.map(g => g.batch_id));
  const batchId = batchIds.size === 1 ? groups[0].batch_id : null;
  // 净额合计仍是用户要补回/重建的份额总量，聚合后只有合计有意义
  const netUnits = groups.reduce((sum, g) => sum + g.net_units, 0);
  const titles = [
    ...new Set(groups.map(g => reconGroupTitle(g.symbol, g.display_name)))
  ];
  // 标的行只在前三个之外还多时收成「等 N 个标的」；fill 阶段全组没代码，
  // reconGroupTitle 会全是「标的代码未填」，那行反而成了噪音 → 只在能认出
  // 标的阶段（reattach / rebuild）保留。unowned 与 fill 同理：组里大量缺码，
  // 聚合后标题行会混进一串「标的代码未填」（标的细节看组卡，不在这里点名）。
  const nameable = stage !== "fill" && stage !== "unowned" && titles.length > 0;
  const symbolFact = !nameable
    ? ""
    : titles.length <= 3
      ? `涉及标的 ${titles.join("、")}`
      : `涉及标的 ${titles.slice(0, 3).join("、")} 等 ${titles.length} 个`;
  // 无归属阶段各组出口不同：阶段文案必须由单组判据派生。否则「等夜间回填、
  // 不用处理」的组会在同一屏收到「补字段/重建/删除」「接下来：逐组处理」。
  const unownedCopy = stage === "unowned" ? unownedStageCopy(groups) : null;
  return finish({
    id: `dangling-${stage}`,
    // rebuild 折入 repair（2026-11-19 场景化）：不再自成任务卡，
    // 进入 rebuild 阶段抽屉时才以场景句露一次
    task: "repair",
    // 改挂会改流水归属（可能还会新建一条持仓），必须先让用户看清目标再点
    state:
      stage === "reattach"
        ? "ready"
        : stage === "mislink"
          ? "judge"
          : "incomplete",
    sourceDomain: "F",
    title: DANGLING_STAGE_TITLE[stage],
    summary: unownedCopy?.summary ?? DANGLING_STAGE_SUMMARY[stage],
    facts: [
      `涉及 ${reconCount(groups.length, "组")}`,
      symbolFact,
      `净额合计 ${reconQuantity(netUnits)}`,
      // 错挂组没有导入批次语义（按标的归属聚合，不按导入时间），不编一条假批次
      stage === "mislink"
        ? ""
        : batchId !== null
          ? reconBatchLabel(groups[0].batch_label, count)
          : "来自多个批次的导入"
    ].filter(Boolean),
    count,
    // 其它阶段的动作名与阶段判据同源；无归属阶段由各组出口决定，没有动作时留空
    actionLabel: unownedCopy?.actionLabel ?? DANGLING_ACTION_LABEL[stage],
    stateReason: unownedCopy?.stateReason ?? DANGLING_STAGE_REASON[stage],
    batchId,
    payload: { kind: "danglingStage", stage, groups }
  });
}

/** 一个阶段的流水条数（各组 txn_count 之和）。单组执行区与阶段标题共用这一个和式。 */
export function danglingStageTxnCount(
  groups: readonly DanglingRefGroup[]
): number {
  return groups.reduce((sum, g) => sum + g.txn_count, 0);
}

/**
 * 阶段面板小节标题：`回补关联 · 3 组 7 条`。
 * 收口进本文件（与 DANGLING_STAGE_TITLE 同地）而不是散在组件里——标题里的
 * 条数必须与队列项 count 同源（danglingStageTxnCount），否则分诊卡 / 队列 /
 * 阶段面板三处各数一遍，聚合口径一改就漂。
 */
export function danglingStageHeading(
  stage: DanglingStage,
  groups: readonly DanglingRefGroup[]
): string {
  return `${DANGLING_ACTION_LABEL[stage]} · ${groups.length} 组 ${danglingStageTxnCount(groups)} 条`;
}

/* ── 补建已清仓持仓（#3962）：之前在首屏一张常驻卡里，现并入「已处理」段 ────
 * 原卡片（DanglingRefSettleClearedHistory）与队列 done 段语义重复（都是「已处理 +
 * 可撤销」），还占了主流程上方的首屏位置。这里把它收敛成一条普通 done 队列项：
 * 卡片给操作编号 / 账本 / 清仓日，点开抽屉给「去该账本查看」与「撤销」。 */
function settleClearedItem(row: SettleClearedHistoryItem): ReconQueueItem {
  const blockedReason = row.undo_block_reason?.trim();
  return finish({
    id: `settle-${row.log_id}`,
    task: "repair",
    state: "done",
    sourceDomain: "F",
    sourceLabel: "清仓补建",
    title: reconGroupTitle(row.symbol, row.name),
    productName: row.name ?? undefined,
    productSymbol: row.symbol ?? undefined,
    summary: `已补建已清仓持仓，保留 ${row.txn_count} 笔交易（未删除任何交易）。`,
    facts: [
      `操作编号 #${row.log_id}`,
      `账本 ${reconLedgerName(row.ledger_name)}`,
      // 清仓日与操作时间同为「日」粒度：旧日志的 cleared_at 可能带时分秒，
      // 统一走 formatDate 归一成 YYYY-MM-DD（2026-12-31 用户定调）。
      `清仓日 ${row.cleared_at ? formatDate(row.cleared_at) : "—"}`,
      row.created_at ? `操作时间 ${formatDate(row.created_at)}` : ""
    ].filter(Boolean),
    count: row.txn_count,
    actionLabel: row.undoable ? "查看并撤销" : "查看记录",
    stateReason: row.undoable
      ? "撤销会把交易还原到账本并删除补建的持仓"
      : `无法撤销：${blockedReason || "该持仓已发生变化"}`,
    batchId: null,
    payload: { kind: "settleCleared", row }
  });
}

/* ── 域 G：缺账本孤儿流水 ───────────────────────────────────────────── */

function orphanItem(row: OrphanLedgerGroup): ReconQueueItem {
  // 组级 + 逐条两级都看：后端把无法归属的原因放在 transactions[].block_reason
  const ready =
    row.block_reason === null &&
    row.transactions.length > 0 &&
    row.transactions.every(t => t.block_reason === null);
  const target = row.resolved_ledger;
  const ledgerName = reconLedgerName(target?.name);
  const summary = ready
    ? `这 ${row.txn_count} 笔流水没有账本，账户名与账本「${ledgerName}」完全一致，可以归入该账本。`
    : row.block_reason ||
      "按账户名找不到唯一对应的账本，系统不会猜测归属，需要先核对账户名。";
  return finish({
    id: `orphan-${row.key}`,
    task: "repair",
    state: ready ? "ready" : "incomplete",
    sourceDomain: "G",
    title: target?.name?.trim() || "找不到归属账本",
    summary,
    facts: [
      reconCount(row.txn_count),
      target ? `拟归入 ${ledgerName}` : "未确定目标账本",
      reconBatchLabel(row.batch_label, row.txn_count)
    ],
    count: row.txn_count,
    actionLabel: ready ? "确认归入账本" : "查看无法归属的原因",
    stateReason: ready
      ? "归属已唯一判定，只改账本一列"
      : "账户名与账本名不一致或有歧义",
    batchId: row.batch_id,
    payload: { kind: "orphan", row }
  });
}

/**
 * 数组守卫：后端一旦返回 HTTP 200 但 body 形状不对（例如把汇总对象当清单返回），
 * `for...of` 会在 computed 里抛错。Vue 对渲染错误很「包容」——不白屏、不崩，
 * 只把 DOM 冻在末次成功渲染（加载态），用户看到的是「一直转圈」而不是报错。
 * 这里统一降级成空数组，让错误态由 loader 的 loadErrors 正常表达。
 */
function rowsOf<T>(value: T[] | null | undefined): T[] {
  return Array.isArray(value) ? value : [];
}

/** 把七域快照收敛成一条待办队列。顺序由调用方排序，本函数不排序。 */
export function buildReconQueue(source: ReconQueueSource): ReconQueueItem[] {
  const items: ReconQueueItem[] = [];

  // 入口唯一：被域 F 悬空组覆盖的孤儿差异只在「修正数据」里出现，不进本队列。
  // 判据与页面计数同源（`utils/rebuildOnly`），否则会出现「角标有 1 条、列表里找不到」。
  const rebuildOnly = rebuildCoveredKeys(source.dangling);
  for (const row of rowsOf(source.discrepancies)) {
    if (row.domain !== "B" && row.domain !== "C") continue;
    if (isRebuildOnlyDiscrepancy(row, rebuildOnly)) continue;
    items.push(discrepancyItem(row));
  }
  for (const row of rowsOf(source.eItems)) items.push(eaccountItem(row));
  for (const row of rowsOf(source.ghostGroups)) items.push(ghostItem(row));
  for (const row of rowsOf(source.ghostIgnored))
    items.push(ghostIgnoredItem(row));
  for (const row of rowsOf(source.taxItems)) items.push(taxItem(row));
  for (const row of rowsOf(source.dividendEvidence))
    items.push(dividendEvidenceItem(row, source.dividendRecomputeLogIds));
  for (const row of rowsOf(source.shareIntegrity))
    items.push(shareIntegrityItem(row));
  // 域 F 按阶段聚合：每阶段最多一条导航项，空阶段不产出（漏斗，2026-11-13）
  const danglingBuckets = bucketByStage(rowsOf(source.dangling?.groups));
  for (const stage of DANGLING_STAGES) {
    const groups = danglingBuckets[stage];
    if (groups.length > 0) items.push(danglingStageItem(stage, groups));
  }
  for (const row of rowsOf(source.orphan?.groups)) items.push(orphanItem(row));
  // 已补建的已清仓持仓（#3962）：并入「已处理」段，不再单独占首屏一张卡
  for (const row of rowsOf(source.settleHistory))
    items.push(settleClearedItem(row));

  return attachDuplicateAccountIdentity(items);
}

/**
 * 同产品有多条真实持仓时，信用卡片必须能区分账户/账本（#3958）。
 *
 * 只在「同一产品出现多个不同 position_id」时补一条账户/账本事实并纳入搜索；
 * 单持仓不追加，避免卡片无意义变长。账本名缺失时退回账本编号，绝不隐藏归属。
 */
function attachDuplicateAccountIdentity(
  items: ReconQueueItem[]
): ReconQueueItem[] {
  const positionsBySymbol = new Map<string, Set<number>>();
  for (const item of items) {
    if (
      !item.productSymbol ||
      (item.payload.kind !== "dividend" && item.payload.kind !== "share")
    ) {
      continue;
    }
    const ids = positionsBySymbol.get(item.productSymbol) ?? new Set<number>();
    ids.add(item.payload.row.position_id);
    positionsBySymbol.set(item.productSymbol, ids);
  }

  return items.map(item => {
    if (
      !item.productSymbol ||
      (item.payload.kind !== "dividend" && item.payload.kind !== "share")
    ) {
      return item;
    }
    if ((positionsBySymbol.get(item.productSymbol)?.size ?? 0) < 2) return item;
    const row = item.payload.row;
    const accountFact = row.account_name
      ? `账户 ${reconAccountName(row.account_name)}`
      : row.ledger_id !== null && row.ledger_id !== undefined
        ? `账本编号 ${row.ledger_id}`
        : "未归账本";
    if (item.facts.includes(accountFact)) return item;
    return {
      ...item,
      facts: [accountFact, ...item.facts],
      searchText: `${item.searchText} ${accountFact}`.toLowerCase()
    };
  });
}

/** 队列默认排序：可直接处理 → 需要判断 → 需先补全 → 已处理；同档按涉及条数降序 */
export function sortQueue(items: ReconQueueItem[]): ReconQueueItem[] {
  return [...items].sort((a, b) => {
    const byState = QUEUE_STATE_ORDER[a.state] - QUEUE_STATE_ORDER[b.state];
    if (byState !== 0) return byState;
    return b.count - a.count;
  });
}

/**
 * 队列展示分段（场景化，2026-11-19）：`incomplete` 折叠进 judge 段。
 * 判据唯一来源：组件一律 import segmentOf，不各自重写 state → segment 映射。
 */
export function segmentOf(item: ReconQueueItem): ReconQueueSegment {
  if (item.state === "done") return "done";
  if (item.state === "ready") return "ready";
  return "judge";
}

export interface ReconQueueFilter {
  task: ReconTaskKey | "all";
  segment: ReconQueueSegment;
  keyword: string;
  batchId: number | "all";
}

export const DEFAULT_QUEUE_FILTER: ReconQueueFilter = {
  task: "all",
  segment: "ready",
  keyword: "",
  batchId: "all"
};

/** 筛选：四个维度同时生效，全部走纯函数，页面只传值 */
export function filterQueue(
  items: ReconQueueItem[],
  filter: ReconQueueFilter
): ReconQueueItem[] {
  const keyword = filter.keyword.trim().toLowerCase();
  return items.filter(item => {
    if (filter.task !== "all" && item.task !== filter.task) return false;
    if (segmentOf(item) !== filter.segment) return false;
    if (filter.batchId !== "all" && item.batchId !== filter.batchId)
      return false;
    if (keyword && !item.searchText.includes(keyword)) return false;
    return true;
  });
}

/**
 * 分段计数（件数，非记录条数）。count === 0 的防御守卫保留：
 * 导入交割单等入口动作已移到页头引导区，不再进队列，按件数口径也不该计数。
 */
export function countBySegment(
  items: ReconQueueItem[],
  task: ReconTaskKey | "all"
): Record<ReconQueueSegment, number> {
  const counts: Record<ReconQueueSegment, number> = {
    ready: 0,
    judge: 0,
    done: 0
  };
  for (const item of items) {
    if (item.count === 0) continue;
    if (task !== "all" && item.task !== task) continue;
    counts[segmentOf(item)] += 1;
  }
  return counts;
}

/** judge 段内某类型待判断的件数（供 ReconTaskChips 计数） */
export function countJudgeItemsByTask(
  items: ReconQueueItem[],
  task: ReconTaskKey
): number {
  return items.filter(
    i => i.task === task && i.count > 0 && segmentOf(i) === "judge"
  ).length;
}

/** 批次下拉选项（去重 + 稳定排序），只列真实存在的批次 */
export function queueBatchOptions(items: ReconQueueItem[]): Array<{
  id: number;
  label: string;
}> {
  const seen = new Map<number, string>();
  for (const item of items) {
    if (item.batchId === null || seen.has(item.batchId)) continue;
    const batchFact = item.facts.find(f => f.startsWith("来自 "));
    seen.set(item.batchId, batchFact ?? `批次 ${item.batchId}`);
  }
  return [...seen.entries()]
    .sort((a, b) => a[0] - b[0])
    .map(([id, label]) => ({ id, label }));
}

/** 可供批量处理的项：只有「可直接处理」且后端判定可修的才能进批量 */
export function batchableItems(items: ReconQueueItem[]): ReconQueueItem[] {
  // 域 F 的阶段聚合项（payload.groups 可能是多组）也纳入：ReconBatchDialog
  // 会把 groups 拍平按目标持仓分组，逐组走既有回补通道（2026-11-13 恢复）。
  return items.filter(
    i =>
      i.state === "ready" &&
      (i.payload.kind === "orphan" || i.payload.kind === "danglingStage")
  );
}

/** 明细行的用户语言（供卡片展开区复用，不再手写 `#57 buy ...`） */
export function danglingDetailLine(
  t: {
    id: number;
    txn_type: string;
    trade_date: string | null;
    quantity: number;
    amount: number;
    position_id: number;
  },
  /** 归属说明：默认按悬空口径写；错挂组由调用方给出「挂在 X 的持仓上」 */
  note?: string
): {
  date: string;
  type: string;
  quantity: string;
  amount: string;
  note: string;
} {
  return {
    date: reconTradeDate(t.trade_date),
    type: reconTxnType(t.txn_type),
    quantity: reconQuantity(t.quantity),
    amount: reconMoneyPhrase(t.amount),
    note: note ?? `指向已删除的持仓（${reconRecordRef(t.position_id)}）`
  };
}

/** 缺账本流水明细行的用户语言 */
export function orphanDetailLine(t: {
  id: number;
  txn_type: string;
  trade_date: string | null;
  account_name: string | null;
  amount: number;
  block_reason: string | null;
  resolved_ledger_id: number | null;
}): {
  date: string;
  type: string;
  account: string;
  amount: string;
  result: string;
  blocked: boolean;
} {
  return {
    date: reconTradeDate(t.trade_date),
    type: reconTxnType(t.txn_type),
    account: reconAccountName(t.account_name),
    amount: reconMoneyPhrase(t.amount),
    result: t.block_reason ?? "可归入对应账本",
    blocked: t.block_reason !== null
  };
}
