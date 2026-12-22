/**
 * 处理区的数据上下文（2026-11-07 新增）。
 *
 * 队列是「用户要看什么」，处理区是「用户要动手做什么」。后者复用既有的域面板，
 * 因为它们承载了归因覆盖、删除重复交易、补全 / 回填 / 撤销等真实写路径与二次确认，
 * 重画一遍只会丢掉这些保护。本文件只定义传入这些面板的只读快照类型。
 */
import type { Acting } from "@/components/EaccountReconcilePanel/model";
import type { ReconciliationItem } from "@/api/eaccount";
import type { WorkbenchDomainKey } from "../constants/domainTabs";
import type {
  DanglingRefList,
  DiscrepancyItem,
  DividendTaxPendingItem,
  GhostDuplicateGroupItem,
  GhostDuplicateIgnore,
  OrphanLedgerList
} from "@/api/reconciliation";

export interface ReconDetailContext {
  bDiscs: DiscrepancyItem[];
  cDiscs: DiscrepancyItem[];
  loading: boolean;
  eItems: ReconciliationItem[];
  eLoading: boolean;
  eActing: Acting;
  ghostGroups: GhostDuplicateGroupItem[];
  ghostIgnored: GhostDuplicateIgnore[];
  ghostLoading: boolean;
  ghostDeletingId: number | null;
  ghostUndoingId: number | null;
  taxItems: DividendTaxPendingItem[];
  taxTotalCents: number;
  taxPendingCount: number;
  /** 按制度暂不扣税（未卖出）的笔数：不进待办，只在列表底部折叠说明 */
  taxDeferredCount: number;
  /** 依法免税（已卖出且持股满一年）的笔数 */
  taxExemptCount: number;
  taxLoading: boolean;
  danglingRefs: DanglingRefList | null;
  danglingLoading: boolean;
  orphanLedgers: OrphanLedgerList | null;
  orphanLoading: boolean;
  /** loader 失败原因，键见 `DETAIL_ERROR_KEY`；空对象表示全部加载成功 */
  errors: Record<string, string>;
  /**
   * 快照已上屏、后台还在刷（#3963）。
   *
   * 抽屉据此收起全部写入口（处理动作 / 投资轨迹），只留只读的来龙去脉：
   * 快照可能是几小时前的，拿它做批量确认 / 清仓 / 删流水都不可撤销。
   */
  writesBlocked: boolean;
}

/** 域 → 负责它的 loader 错误键。失败时只重试这一个 loader，不整页重跑。 */
export const DETAIL_ERROR_KEY: Record<string, string> = {
  A: "eaccount",
  B: "discrepancies",
  C: "discrepancies",
  D: "ghost",
  E: "tax",
  F: "dangling",
  G: "orphan"
};

/** 域 → 负责它的 loader 标志位（哪一个 `*Loading` 代表该域正在取数） */
const DOMAIN_LOADING_KEY = {
  A: "eLoading",
  B: "loading",
  C: "loading",
  D: "ghostLoading",
  E: "taxLoading",
  F: "danglingLoading",
  G: "orphanLoading"
} as const satisfies Record<WorkbenchDomainKey, keyof ReconDetailContext>;

/**
 * 抽屉要不要盖遮罩（2026-12-22 从 `ReconQueueDetail.vue` 提取）。
 *
 * 三条判据的顺序有意义：
 * 1. 选中单条 / 单组时内容由队列数据驱动，不需要遮罩（盖上去会挡住正在看的行）；
 * 2. 该域 loader 已报错时不盖——错误有 `SoftBanner` 与重试按钮，盖遮罩等于让人看不见原因；
 * 3. 否则看该域的 `*Loading`。
 *
 * 放在 utils 里是因为 `ReconQueueDetail.vue` 顶到 400 行门禁（#980）：这类纯判据不该跟模板抢行数。
 */
export function detailLoadingOf(
  ctx: ReconDetailContext,
  domain: WorkbenchDomainKey | null,
  errorKey: string,
  hasItem: boolean
): boolean {
  if (hasItem) return false;
  if (ctx.errors[errorKey]) return false;
  const key = domain ? DOMAIN_LOADING_KEY[domain] : null;
  return key ? Boolean(ctx[key]) : false;
}
