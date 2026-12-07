/**
 * 「这一笔流水属于哪一轮」——交易流水页「所属轮次」入口的取数与状态。
 *
 * ## 为什么按 `txn_id` 认轮，而不是按日期区间猜
 *
 * 轮内逐笔（`legs`）里每条都带流水 id，后端 FIFO 配对时就是按流水逐笔记账的。
 * 拿「日期落在首买~末卖之间」去反查会同时命中同一标的的**相邻两轮**（A 轮末卖与
 * B 轮首买常常是同一周），而 `txn_id` 是唯一事实：一条流水只可能落在一条 leg 上。
 *
 * ## 为什么要显式开 `include_cash_equivalents`
 *
 * 复盘页 / 账户页的统计**默认剔除**货基与逆回购（与 XIRR 同口径），因为它们的
 * 「盈亏」不是同一回事。但这个入口回答的是「这笔卖出算在哪一轮」，不是统计——
 * 货基的卖出同样有轮次，沿用默认排除只会让用户点了得到「未找到」，等于说谎。
 *
 * ## 缓存
 *
 * 按 symbol 缓存整份轮次（含 legs）。一页流水里同一只标的常出现好几笔（建仓、
 * 加仓、减仓…），每点一次就重拉一次纯属浪费；失败**不写缓存**，下次点还能重试。
 */
import { ref } from "vue";
import { ElMessage } from "element-plus";
import { getClearedCycles, type ClearedCycle } from "@/api/summary";
import { errorMessageOf } from "@/utils/errorMessage";

/** 定位所需的最小流水信息（`TransactionRow` / `TransactionRecord` 都满足） */
export interface CycleTxnRef {
  id: number;
  symbol?: string | null;
}

export function useTxnCycle() {
  const drawerVisible = ref(false);
  const selected = ref<ClearedCycle | null>(null);
  /** 正在定位的行 id：入口按钮据此显示 loading，同时充当连点保护 */
  const resolvingId = ref<number | null>(null);

  /** symbol → 该标的全部轮次（含 legs / 进行中）。见文件头「缓存」 */
  const cache = new Map<string, Promise<ClearedCycle[]>>();

  function loadCycles(symbol: string): Promise<ClearedCycle[]> {
    const hit = cache.get(symbol);
    if (hit) return hit;
    const task = getClearedCycles({
      symbol,
      include_legs: true,
      include_open: true,
      include_post_clear: true,
      include_cash_equivalents: true
    })
      .then(res => [
        ...(res?.data?.cycles ?? []),
        ...(res?.data?.open_cycles ?? [])
      ])
      .catch((e: unknown) => {
        cache.delete(symbol);
        throw e;
      });
    cache.set(symbol, task);
    return task;
  }

  /**
   * 打开某笔流水所属的轮次抽屉。
   *
   * 找不到时**不打开抽屉**、只给一句解释：抽屉里没有轮次就是一片「--」，
   * 那比一句「未归入任何轮次」更像 bug。
   */
  async function openByTxn(txn: CycleTxnRef) {
    const symbol = (txn.symbol ?? "").trim();
    if (!symbol) {
      ElMessage.info("这笔流水没有关联产品，无法定位轮次");
      return;
    }
    if (resolvingId.value !== null) return;

    resolvingId.value = txn.id;
    try {
      const cycles = await loadCycles(symbol);
      const hit = cycles.find(c =>
        (c.legs ?? []).some(leg => leg.txn_id === txn.id)
      );
      if (!hit) {
        ElMessage.info(
          "这笔流水未归入任何清仓轮次（没有可配对的买入，或该笔没有份额）"
        );
        return;
      }
      selected.value = hit;
      drawerVisible.value = true;
    } catch (e) {
      ElMessage.error(errorMessageOf(e) || "读取清仓轮次失败");
    } finally {
      resolvingId.value = null;
    }
  }

  return { drawerVisible, selected, resolvingId, openByTxn };
}
