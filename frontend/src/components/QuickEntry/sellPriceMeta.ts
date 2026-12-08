import { TRADE_FIELD_LABELS } from "@/constants";

/**
 * 卖出价格框的标签与提示。
 *
 * 基金是「成交价 / 净值」双语义：净值只是缺省值，交割单上的场内成交价才是权威
 * （LOF 折溢价场景，如 162411 成交价 0.828 / 当日净值 0.7681）。与买入侧
 * BuyPriceField 同一口径，避免两个表单对同一场景给出不同提示。
 */
export function sellPriceMeta(type: string): { label: string; hint: string } {
  return type === "fund"
    ? {
        label: "成交价 / 净值",
        hint: "可按交割单填写成交价；留空则自动取当日净值"
      }
    : {
        label: TRADE_FIELD_LABELS.price,
        hint: "默认为成本价，可按实际成交价修改"
      };
}
