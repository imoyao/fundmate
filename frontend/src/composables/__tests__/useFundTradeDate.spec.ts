/**
 * `useFundTradeDate`：确认日计算必须把 symbol 交给后端判定 QDII（#3592）。
 *
 * 为什么钉这个契约：前端曾写死 `fund_type: "domestic"`，QDII（118001 等）被按 T+1
 * 算确认日；判定真源在后端 services/common/qdii_classifier，前端只负责传 symbol。
 * 反向验证：把 symbol 去掉 / 改回写死 domestic，下面的断言必须转红。
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

const { calcFundConfirmDate } = vi.hoisted(() => ({
  calcFundConfirmDate: vi.fn()
}));

vi.mock("@/api/utils", () => ({ calcFundConfirmDate }));

const { navCache } = vi.hoisted(() => ({
  navCache: { getNav: vi.fn() }
}));

vi.mock("@/composables/useNavCache", () => ({ navCache }));

import { useFundTradeDate } from "../useFundTradeDate";

describe("useFundTradeDate：把 symbol 交给后端判定 QDII", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    calcFundConfirmDate.mockResolvedValue({
      data: { actual_trade_date: "2026-04-14", confirm_date: "2026-04-16" }
    });
    navCache.getNav.mockResolvedValue(null);
  });

  it("传 symbol、不传 fund_type（避免覆盖后端判定）", async () => {
    const { calcConfirmAndNav } = useFundTradeDate();
    await calcConfirmAndNav({ tradeDate: "2026-04-14", symbol: "118001" });

    expect(calcFundConfirmDate).toHaveBeenCalledWith({
      trade_date: "2026-04-14",
      symbol: "118001",
      is_after_15: false
    });
  });

  it("结果沿用后端返回的 T+2 确认日，不本地重算", async () => {
    const { calcConfirmAndNav, confirmDate } = useFundTradeDate();
    const result = await calcConfirmAndNav({
      tradeDate: "2026-04-14",
      symbol: "118001"
    });
    expect(result?.confirmDate).toBe("2026-04-16");
    expect(confirmDate.value).toBe("2026-04-16");
  });

  it("无 symbol 时不传该字段，也不写死 fund_type", async () => {
    const { calcConfirmAndNav } = useFundTradeDate();
    await calcConfirmAndNav({ tradeDate: "2026-04-14" });

    expect(calcFundConfirmDate).toHaveBeenCalledWith({
      trade_date: "2026-04-14",
      is_after_15: false
    });
  });

  it("isAfter15 仍原样透传", async () => {
    const { calcConfirmAndNav } = useFundTradeDate();
    await calcConfirmAndNav({
      tradeDate: "2026-04-14",
      symbol: "110001",
      isAfter15: true
    });
    expect(calcFundConfirmDate).toHaveBeenCalledWith({
      trade_date: "2026-04-14",
      symbol: "110001",
      is_after_15: true
    });
  });
});
