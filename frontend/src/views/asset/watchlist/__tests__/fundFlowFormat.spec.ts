import { describe, expect, it } from "vitest";
import { formatFundFlowAmount } from "@/utils/fundFlowFormat";

/** 表格列与抽屉分区共用同一格式化口径，防两处各写一遍 */
describe("主力净流入金额格式", () => {
  it("亿元 / 万元自适应", () => {
    expect(formatFundFlowAmount(123456789)).toBe("1.23亿");
    expect(formatFundFlowAmount(1234567)).toBe("123万");
    expect(formatFundFlowAmount(-25000000)).toBe("-2500万");
  });

  it("无数据与脏值降级破折号，不填 0", () => {
    expect(formatFundFlowAmount(null)).toBe("—");
    expect(formatFundFlowAmount(undefined)).toBe("—");
    expect(formatFundFlowAmount(NaN)).toBe("—");
  });
});
