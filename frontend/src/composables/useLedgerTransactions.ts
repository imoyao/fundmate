import { ref, type Ref } from "vue";
import { ElMessage } from "element-plus";
import type { DividendMode } from "@/constants";
import { getLedgerTransactions } from "@/api/ledger";
import type { LedgerDetailApi } from "./useLedgerDetail";

/** 交易行（GET /api/ledgers/{id}/transactions/ 分页 items） */
export interface LedgerTxnRow {
  id: number;
  confirm_date?: string | null;
  trade_date?: string | null;
  asset_type?: string | null;
  ledger_id?: number;
  position_id?: number | null;
  position_name?: string;
  symbol?: string;
  txn_type: string;
  /** 展示类型（设计 §3.4）：转换腿 = convert，其余等于 txn_type */
  display_type?: string | null;
  /** 转换腿的组信息；非转换腿为 null */
  conversion?: import("@/api/transactions").ConversionMeta | null;
  /** 转托管腿的组信息；非转托管腿为 null */
  transfer?: import("@/api/transactions").TransferMeta | null;
  /** 分红方式（仅 dividend 行）；非分红为 null */
  dividend_mode?: DividendMode | null;
  /** 配对再投买入的净值（元）/ 份额（份）；非再投为 null */
  reinvest_nav?: number | null;
  reinvest_shares?: number | null;
  price?: number;
  quantity?: number;
  amount?: number;
  fee?: number;
  notes?: string | null;
}

export interface LedgerTransactionsApi {
  transactionsSearch: Ref<string>;
  transactionsPage: Ref<number>;
  transactionsPageSize: number;
  transactionsList: Ref<LedgerTxnRow[]>;
  transactionsTotal: Ref<number>;
  loadTransactions: (page?: number) => Promise<void>;
  resetCache: () => void;
}

/**
 * 交易流水 Tab 的数据加载、搜索、分页、筛选相关状态与函数。
 * 共享状态（ledgerId / holdingsList / loadHoldings）由 useLedgerDetail 持有并传入，
 * 避免重复声明导致状态分裂；交易列表自身状态在此 composable 内私有。
 */
export function useLedgerTransactions(
  detail: LedgerDetailApi
): LedgerTransactionsApi {
  const transactionsPage = ref(1);
  const transactionsPageSize = 20;
  const transactionsList = ref<LedgerTxnRow[]>([]);
  const transactionsTotal = ref(0);
  const transactionsSearch = ref("");

  // 交易记录加载
  async function loadTransactions(page = 1) {
    transactionsPage.value = page;
    try {
      const res = await getLedgerTransactions(Number(detail.ledgerId.value), {
        page,
        per_page: transactionsPageSize,
        search: transactionsSearch.value.trim() || undefined
      });
      const result = (
        res as { data?: { items?: LedgerTxnRow[]; total?: number } }
      )?.data;
      transactionsList.value = result?.items ?? [];
      transactionsTotal.value = result?.total ?? 0;
    } catch {
      ElMessage.error("交易记录加载失败");
    }
  }

  /** 清空交易列表缓存（删除持仓 / 迁移提交后调用，保证切换 Tab 自动拉取最新数据） */
  function resetCache() {
    transactionsList.value = [];
    transactionsTotal.value = 0;
  }

  const api: LedgerTransactionsApi = {
    transactionsSearch,
    transactionsPage,
    transactionsPageSize,
    transactionsList,
    transactionsTotal,
    loadTransactions,
    resetCache
  };

  // 反向绑定：让 useLedgerDetail 的搜索 / 全局刷新 / 删除持仓可触发交易列表刷新或清缓存
  detail.bindTransactions(api);

  return api;
}
