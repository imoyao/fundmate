/**
 * 对账工作台产品展示数据适配（供 `ReconProductDisplay` 消费）。
 *
 * 全站产品信息展示唯一实现是 `ProductDisplay`；对账侧的差异只在于
 * 「特殊码（现金）不是产品」与「缺代码」两类脏数据，这里统一收口，
 * 组件不再各自拼 `名称 · 代码`。
 */
import { CASH_SYMBOL_HINT, specialSymbolLabel } from "./reconLabels";

export interface ReconProduct {
  symbol: string;
  name: string;
  /** 特殊码（现金）与缺代码都不显示 `# 代码` 与复制按钮 */
  showCode: boolean;
  /** 现金等非产品标的的补充说明；普通产品为空串 */
  note: string;
}

export function reconProductOf(
  symbol?: string | null,
  displayName?: string | null
): ReconProduct {
  const code = (symbol ?? "").trim();
  const name = (displayName ?? "").trim();
  const special = specialSymbolLabel(code);
  if (special) {
    return {
      symbol: code,
      name: special,
      showCode: false,
      note: CASH_SYMBOL_HINT
    };
  }
  if (!code) {
    return {
      symbol: "",
      name: name || "标的代码未填",
      showCode: false,
      note: ""
    };
  }
  return { symbol: code, name: name || code, showCode: true, note: "" };
}
