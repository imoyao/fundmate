// frontend/src/api/products/narrative.ts
// 产品页「页内解读」（#1356）：按需生成，只做本页客观数据的跨区块关联解读。
import { http } from "@/utils/http";
import type { ApiResponse } from "@/api/types";
import type { AgentBlock } from "@/api/agent";

/** 后端 services/product/product_narrative.py 出参（与账本精灵共用三小节块结构） */
export interface ProductNarrative {
  /** 固定徽标「AI 生成 · 待核对」，与「客观参考」卡区分 */
  label: string;
  caliber_version: number;
  as_of: string;
  content: string;
  blocks: AgentBlock[] | null;
  /** 本页实际可用、被纳入解读的事实块名 */
  available_sections: string[];
  has_facts: boolean;
}

export interface ProductNarrativeParams {
  symbol: string;
  asset_type: "fund" | "stock" | "index" | "etf";
}

/**
 * 按需生成本页解读。与账本精灵共用大模型额度（BYOK / 系统试用额度），
 * 只接受标的身份，不接受自由提问（自由追问走「问这个」跳 Agent）。
 */
export function generateProductNarrative(params: ProductNarrativeParams) {
  return http.request<ApiResponse<ProductNarrative>>(
    "post",
    "/api/products/narrative/",
    { data: params }
  );
}
