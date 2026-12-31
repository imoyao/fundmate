/**
 * 对账抽屉（`components/ReconQueueDetail.vue` / `ReconInvestmentTrail.vue`）
 * 的三条纯判据，2026-11-12 从组件里下沉：组件要守 `check_vue_size.mjs` 的
 * 400 行门禁，判据本体离开 Vue 上下文才能被 vitest 直接覆盖。
 */
import type { DanglingRefGroup } from "@/api/reconciliation";
import type { ReconQueueItem, ReconQueuePayload } from "./reconQueue";

/**
 * 单组执行区才给产品标识 / 轨迹取数键：只有 `groups.length === 1` 时
 * 「这笔」有唯一标的与唯一账本可指认；多组阶段聚合（导航项）返回 null，
 * 头部退回阶段标题、轨迹不开启——聚合项没有单一标的，硬取 groups[0]
 * 会把整阶段流水伪装成一笔。
 */
function singleDanglingGroup(
  groups: DanglingRefGroup[]
): DanglingRefGroup | null {
  return groups.length === 1 ? groups[0] : null;
}

/** 抽屉头部要的「产品标识」：payload 里能取到的 symbol + 名称 */
export interface ReconAssetRef {
  symbol: string;
  name: string | null;
}

/**
 * 抽屉头部的产品标识来源。产品名 + 代码在**同一屏内只说一次**（owner 截图
 * 指出头部与「来龙去脉」卡各说一遍是在侵占决策空间）：头部用
 * `reconAssetHeading`，卡片不再复述。
 *
 * 域 G / import 这类待办指认的是**账本或入口**而不是产品（orphan 的标题就是
 * 账本名），返回 null 让头部退回队列项原标题——此时不存在「产品名说两遍」。
 */
export function reconItemAsset(
  payload: ReconQueuePayload
): ReconAssetRef | null {
  switch (payload.kind) {
    case "discrepancy":
      return {
        symbol: payload.row.symbol,
        name: payload.row.display_name ?? null
      };
    case "danglingStage": {
      const group = singleDanglingGroup(payload.groups);
      return group
        ? { symbol: group.symbol, name: group.display_name ?? null }
        : null;
    }
    case "tax":
      return { symbol: payload.row.symbol, name: payload.row.name || null };
    case "dividend":
      return { symbol: payload.row.symbol, name: payload.row.name || null };
    case "share":
      return { symbol: payload.row.symbol, name: payload.row.name || null };
    case "ghost":
      return {
        symbol: payload.row.symbol,
        name: payload.row.display_name ?? null
      };
    case "ghostIgnored":
      // 忽略快照的 symbol 可能为 null：给空串让头部退回 item.title
      return {
        symbol: payload.row.symbol ?? "",
        name: payload.row.display_name ?? null
      };
    case "eaccount":
      return { symbol: payload.row.symbol, name: payload.row.name || null };
    case "settleCleared":
      return {
        symbol: payload.row.symbol ?? "",
        name: payload.row.name ?? null
      };
    default:
      return null;
  }
}

/** 投资轨迹的取数键：只消费确实带 symbol 的原始对象；无产品（orphan/import）返回 null */
export function reconTrailQuery(
  payload: ReconQueuePayload
): { symbol: string; ledgerId: number | null } | null {
  switch (payload.kind) {
    case "discrepancy":
      return { symbol: payload.row.symbol, ledgerId: payload.row.ledger_id };
    case "tax":
      // 红利税待办带分红流水的真实账本，按账本 + 代码查轨迹
      return {
        symbol: payload.row.symbol,
        ledgerId: payload.row.ledger_id ?? null
      };
    case "dividend":
      // 分红证据缺口：同一持仓既看分红又看买入流水，按账本 + 代码查轨迹
      return {
        symbol: payload.row.symbol,
        ledgerId: payload.row.ledger_id ?? null
      };
    case "share":
      // 份额被流水反证：按持仓所属账本 + 代码查轨迹，看流水到底缺哪条腿
      return {
        symbol: payload.row.symbol,
        ledgerId: payload.row.ledger_id ?? null
      };
    case "eaccount":
    case "ghost":
      return { symbol: payload.row.symbol, ledgerId: null };
    case "danglingStage": {
      const group = singleDanglingGroup(payload.groups);
      return group ? { symbol: group.symbol, ledgerId: group.ledger_id } : null;
    }
    default:
      return null;
  }
}

/** 抽屉头部的账本引用：有 id 才可跳转；E账户归因只给名称、不给 id */
export interface ReconLedgerRef {
  ledgerId: number | null;
  ledgerName: string | null;
}

/**
 * 头部账本 chip 的唯一取数口。ghost/import 没有单一账本，返回 null；
 * 单账本类 payload 一律返回（id 为空交给未归账本警告，不在头部猜别名）。
 */
export function reconLedgerRef(
  payload: ReconQueuePayload
): ReconLedgerRef | null {
  switch (payload.kind) {
    case "discrepancy":
    case "tax":
    case "dividend":
    case "share":
      return {
        ledgerId: payload.row.ledger_id ?? null,
        ledgerName: null
      };
    case "danglingStage": {
      const group = singleDanglingGroup(payload.groups);
      return group
        ? { ledgerId: group.ledger_id ?? null, ledgerName: null }
        : null;
    }
    case "eaccount":
      return {
        ledgerId: null,
        ledgerName: payload.row.attributed_to?.trim() || null
      };
    case "settleCleared":
      return {
        ledgerId: payload.row.ledger_id ?? null,
        ledgerName: payload.row.ledger_name ?? null
      };
    default:
      return null;
  }
}

/** 份额 oversold_cleared 只需看轨迹，动作区（无按钮）整块不渲染，避免空卡片占位 */
export function hasReconActionPanel(item: ReconQueueItem | null): boolean {
  if (!item) return false;
  const payload = item.payload;
  if (
    payload.kind === "share" &&
    payload.row.flow_state === "oversold_cleared" &&
    item.state !== "done"
  ) {
    return false;
  }
  return true;
}
