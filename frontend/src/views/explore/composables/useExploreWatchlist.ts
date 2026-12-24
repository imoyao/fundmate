// frontend/src/views/explore/composables/useExploreWatchlist.ts
/**
 * 探市页「观察列表」区块的数据与行为（2026-09-12 从 explore/index.vue 抽出，见 #980
 * 「第三步：抽自定义 Hook」）。
 *
 * 抽取原因：index.vue 曾把「本地持仓 + 实时估值 + 表格派生 + 状态指示 + 收藏/移除」
 * 全部内联，主文件 618 行远超 #980 建议的 200~300 行上限，且页面无法回归「只做编排」。
 *
 * 边界：本 composable 只管**数据与列表行为**；页面级导航（去自选页 / 去登录）
 * 仍留在 index.vue，因为它属于页面编排职责。
 */
import type { HoldingRow, QuoteLike } from "../types";
import { ref, computed, watch, onMounted, h } from "vue";
import { ElMessage, ElButton } from "element-plus";
import { useLocalHoldings } from "@/composables/useLocalHoldings";
import { useRealtimeQuotes } from "@/composables/useRealtimeQuotes";
import { useAuthState } from "@/composables/useAuthState";
import { createWatchlistItem } from "@/api/watchlist";
import { roundToCents } from "@/utils/currency";
import {
  buildExternalQuoteUrl,
  type ExternalLinkCommand
} from "@/utils/externalQuoteLinks";
import type { Router } from "vue-router";

/** 观察列表行（本地持仓 + 实时行情合并后的展示模型） */
export interface ExploreWatchlistRow {
  symbol: string;
  type: string;
  name: string;
  [key: string]: unknown;
}

/**
 * @param router 由调用方注入，避免 composable 内部重复 useRouter（便于测试）
 */
export function useExploreWatchlist(router: Router) {
  const { isAuthenticated } = useAuthState();

  // ================================================================
  // 本地持仓（useLocalHoldings 初始化失败时降级为空实现，保证页面不白屏）
  // ================================================================
  let localHoldings;
  try {
    localHoldings = useLocalHoldings();
  } catch (e) {
    console.error("useLocalHoldings 初始化失败:", e);
    localHoldings = {
      holdings: ref([]),
      addHolding: () => ({ success: false, message: "初始化失败" }),
      removeHolding: () => {},
      updateHolding: () => {},
      clearAll: () => {},
      getHoldingsForQuotes: () => [],
      isPureObservationMode: computed(() => false),
      totalCount: computed(() => 0)
    };
  }

  const holdings = localHoldings.holdings;
  const addHolding = localHoldings.addHolding;
  const removeHolding = localHoldings.removeHolding;
  const getHoldingsForQuotes = localHoldings.getHoldingsForQuotes;
  const totalCount = localHoldings.totalCount;
  const isPureObservationMode = localHoldings.isPureObservationMode;

  // ================================================================
  // 实时估值
  // ================================================================
  const {
    items,
    summary,
    enabled,
    toggle,
    status,
    lastUpdateTime,
    refreshInterval,
    setRefreshInterval,
    manualRefresh
  } = useRealtimeQuotes(
    () => {
      try {
        return getHoldingsForQuotes();
      } catch {
        return [];
      }
    },
    () => undefined
  );

  const quotesMap = computed(() => {
    const map: Record<string, QuoteLike> = {};
    if (!items || !items.value) return map;
    items.value.forEach(item => {
      if (item.symbol) {
        map[item.symbol] = item as unknown as QuoteLike;
      }
    });
    return map;
  });

  watch(
    () => holdings.value,
    newHoldings => {
      if (enabled.value && newHoldings && newHoldings.length > 0) {
        manualRefresh();
      }
    },
    { deep: true }
  );

  /** 页面挂载后开启实时刷新（幂等） */
  const startRealtime = () => {
    if (!enabled.value) {
      toggle(true);
    }
  };

  // ================================================================
  // 表格数据：本地持仓 × 实时行情
  // ================================================================
  const loading = ref(false);

  const tableData = computed(() => {
    try {
      let hold: HoldingRow[] = [];
      if (
        localHoldings &&
        typeof localHoldings.holdings === "object" &&
        "value" in localHoldings.holdings
      ) {
        const h = localHoldings.holdings.value;
        if (Array.isArray(h)) {
          hold = h;
        }
      }
      if (hold.length === 0) return [];

      const map = quotesMap.value;
      return hold.map(h => {
        const quote = map[h.symbol] || null;
        const price = quote?.currentPrice ?? 0;
        const changePct = quote?.changePct ?? 0;
        const cost = h.costPrice ?? 0;
        const qty = h.quantity ?? 0;
        const prevClose = quote?.prevClose ?? price;
        // 走 Money 口径：盈亏计算收口到「分」，与 valuationEngine 汇总层一致，
        // 避免裸 float 乘加漂移（#1776 B9）。展示层仍由 MoneyDisplay 负责格式化。
        const pnl = roundToCents((price - prevClose) * qty);
        // 行情缺失时不能把 price 当 0 代入持仓收益：否则 (0 - cost) * qty
        // 会显示成巨额虚假亏损；无行情应视为「无盈亏」。
        const positionPnl = quote ? roundToCents((price - cost) * qty) : 0;
        return {
          ...h,
          quote,
          price,
          changePct,
          pnl,
          positionPnl
        };
      });
    } catch {
      return [];
    }
  });

  // ================================================================
  // 状态指示器
  // ================================================================
  const statusClass = computed(() => {
    switch (status.value) {
      case "trading":
        return "status-trading";
      case "closed":
        return "status-closed";
      case "error":
        return "status-error";
      default:
        return "status-idle";
    }
  });

  const statusText = computed(() => {
    switch (status.value) {
      case "trading":
        return "实时更新";
      case "closed":
        return "休市中";
      case "error":
        return "连接异常";
      default:
        return "等待中";
    }
  });

  // ================================================================
  // 列表行为
  // ================================================================
  /** 移除（确认框在子组件内，这里只负责真正移除） */
  const handleRemove = (id: string) => {
    const removed = holdings.value.find(r => String(r.id) === String(id));
    removeHolding(id);
    if (!removed) {
      ElMessage.success("已移除");
      return;
    }
    // #3870：成功提示带资产名 + 「撤销」（本地观察列表，轻量恢复）
    ElMessage({
      type: "success",
      duration: 5000,
      message: h("span", { class: "removed-toast" }, [
        `已移除「${removed.name}」`,
        h(
          ElButton,
          {
            link: true,
            size: "small",
            type: "primary",
            onClick: () =>
              undoRemove(
                removed as { symbol: string; name: string; type: string }
              )
          },
          () => "撤销"
        )
      ])
    });
  };

  /** 撤销移除：把刚才移除的资产加回本地观察列表（#3870） */
  const undoRemove = (row: { symbol: string; name: string; type: string }) => {
    const res = addHolding({
      symbol: row.symbol,
      name: row.name,
      type: row.type
    });
    if (res.success) ElMessage.success(`已恢复「${row.name}」`);
    else ElMessage.warning(res.message || "恢复失败，请重新添加");
  };

  /** 深度分析跳转（外部工具） */
  const handleJump = (row: ExploreWatchlistRow, command: string) => {
    const url = buildExternalQuoteUrl(
      row.symbol,
      command as ExternalLinkCommand
    );
    if (url) {
      window.open(url, "_blank");
    }
  };

  /**
   * 收藏到自选（#822 todo2）：已登录 → 写后端；未登录 → 记住意图、引导登录，
   * 登录回到探市页后自动续做（#3863）。
   */
  const PENDING_COLLECT_KEY = "pending_collect_after_login";

  /** 收藏一条（已登录路径，payload 构造集中在此，handleFavorite 与登录续做共用） */
  const collect = async (
    row: Pick<ExploreWatchlistRow, "symbol" | "name" | "type">
  ) => {
    try {
      await createWatchlistItem({
        symbol: row.symbol,
        name: row.name,
        asset_type: row.type,
        // venue 必传：后端 normalize_and_infer_venue 对非 fund 且无 venue 的标的
        // 直接 ValueError('缺少 asset_type 或 venue') → 400「收藏失败」。
        // 场外基金 OTC，其余（股票/ETF/指数等场内标的）EXCHANGE，与后端口径一致
        venue: row.type === "fund" ? "OTC" : "EXCHANGE"
      });
      // #3871：成功提示给「查看自选」核验入口（不只说「已收藏」）
      ElMessage({
        type: "success",
        duration: 5000,
        message: h("span", { class: "collect-toast" }, [
          `已收藏「${row.name}」到自选`,
          h(
            ElButton,
            {
              link: true,
              size: "small",
              type: "primary",
              onClick: () => router.push("/watchlist")
            },
            () => "查看自选"
          )
        ])
      });
    } catch (e: unknown) {
      // 409 = 后端查重命中「该资产已在自选列表中」：是预期结果不是故障，
      // 用 warning 提示而非 error（否则用户重复点击会看到一串红色报错）
      const status = (e as { response?: { status?: number } })?.response
        ?.status;
      if (status === 409) {
        ElMessage.warning(`「${row.name}」已在自选中，无需重复收藏`);
        return;
      }
      const msg = e instanceof Error ? e.message : String(e);
      ElMessage.error(msg || "收藏失败，请重试");
    }
  };

  const handleFavorite = async (row: ExploreWatchlistRow) => {
    if (!isAuthenticated.value) {
      ElMessage.warning("登录后可收藏到自选，立即注册解锁跨设备同步");
      // #3863：记住待收藏意图 + 回原页，登录后由 resumePendingCollect 续做
      try {
        sessionStorage.setItem(
          PENDING_COLLECT_KEY,
          JSON.stringify({ symbol: row.symbol, name: row.name, type: row.type })
        );
      } catch {
        /* 隐私模式无 sessionStorage：仅丢失自动续做，不影响登录回原页 */
      }
      router.push({
        path: "/login",
        query: { redirect: router.currentRoute.value.fullPath || "/explore" }
      });
      return;
    }
    await collect(row);
  };

  /** 登录回到探市页后：如有待收藏意图则自动续做一次并清掉（#3863） */
  const resumePendingCollect = async () => {
    if (!isAuthenticated.value) return;
    let raw: string | null = null;
    try {
      raw = sessionStorage.getItem(PENDING_COLLECT_KEY);
    } catch {
      return;
    }
    if (!raw) return;
    try {
      sessionStorage.removeItem(PENDING_COLLECT_KEY);
    } catch {
      /* ignore */
    }
    try {
      const p = JSON.parse(raw) as {
        symbol?: string;
        name?: string;
        type?: string;
      };
      if (p?.symbol && p?.name && p?.type) {
        await collect(p as { symbol: string; name: string; type: string });
      }
    } catch {
      /* 坏数据忽略，不影响页面 */
    }
  };

  // 登录成功回探市页时自动续做（未登录 / 无意向时直接 no-op）
  onMounted(() => {
    void resumePendingCollect();
  });

  return {
    // 数据
    addHolding,
    quotesMap,
    tableData,
    loading,
    totalCount,
    isPureObservationMode,
    summary,
    // 状态
    statusClass,
    statusText,
    refreshInterval,
    lastUpdateTime,
    setRefreshInterval,
    manualRefresh,
    // 行为
    startRealtime,
    handleRemove,
    handleJump,
    handleFavorite,
    resumePendingCollect
  };
}
