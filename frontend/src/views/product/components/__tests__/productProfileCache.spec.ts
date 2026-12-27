import { beforeEach, describe, expect, it, vi } from "vitest";

const getFundProfile = vi.fn();
const getFundPerformance = vi.fn();
const getStockProfile = vi.fn();
const fetchIndexReturns = vi.fn();

vi.mock("@/api/products", () => ({
  getFundProfile: (...args: unknown[]) => getFundProfile(...args),
  getFundPerformance: (...args: unknown[]) => getFundPerformance(...args),
  getStockProfile: (...args: unknown[]) => getStockProfile(...args),
  fetchIndexReturns: (...args: unknown[]) => fetchIndexReturns(...args)
}));

const {
  fetchFundProfile,
  fetchFundPerformance,
  fetchStockProfile,
  fetchIndexReturnsCached,
  resetProductProfileCaches
} = await import("../productProfileCache");

describe("productProfileCache：hero 锚点与下方区块共用同一次请求（#1734）", () => {
  beforeEach(() => {
    resetProductProfileCaches();
    getFundProfile.mockReset();
    getFundPerformance.mockReset();
    getStockProfile.mockReset();
    fetchIndexReturns.mockReset();
  });

  it("业绩与风险：业绩卡与五维诊断共用一次请求", async () => {
    getFundPerformance.mockResolvedValue({ data: { applicable: true } });
    const a = await fetchFundPerformance("023887");
    const b = await fetchFundPerformance("023887");
    expect(a).toBe(b);
    expect(getFundPerformance).toHaveBeenCalledTimes(1);
  });

  it("基金资料：第二次调用命中缓存，不再发请求", async () => {
    getFundProfile.mockResolvedValue({ data: { fund_code: "023887" } });
    const a = await fetchFundProfile("023887");
    const b = await fetchFundProfile("023887");
    expect(a).toBe(b);
    expect(getFundProfile).toHaveBeenCalledTimes(1);
  });

  it("基金资料：并发调用共用同一个在途请求", async () => {
    let resolve: (v: unknown) => void = () => {};
    getFundProfile.mockReturnValue(
      new Promise(r => {
        resolve = r;
      })
    );
    const a = fetchFundProfile("023887");
    const b = fetchFundProfile("023887");
    resolve({ data: { fund_code: "023887" } });
    await Promise.all([a, b]);
    expect(getFundProfile).toHaveBeenCalledTimes(1);
  });

  it("股票行情：缓存键带 market（不同市场不串数据）", async () => {
    getStockProfile.mockResolvedValue({ data: { close: 5.13 } });
    await fetchStockProfile("600029", "CN_A");
    await fetchStockProfile("600029", "CN_B");
    await fetchStockProfile("600029", "CN_A");
    expect(getStockProfile).toHaveBeenCalledTimes(2);
  });

  it("指数收益：同码只取一次；失败不缓存（下一次仍会重试）", async () => {
    fetchIndexReturns.mockRejectedValueOnce(new Error("boom"));
    await expect(fetchIndexReturnsCached("000906")).rejects.toThrow("boom");

    fetchIndexReturns.mockResolvedValueOnce({ data: { close: 5230.63 } });
    const ok = await fetchIndexReturnsCached("000906");
    expect(ok.close).toBe(5230.63);
    expect(fetchIndexReturns).toHaveBeenCalledTimes(2);
  });

  it("不同代码各取一次，互不串数据", async () => {
    getFundProfile
      .mockResolvedValueOnce({ data: { fund_code: "A" } })
      .mockResolvedValueOnce({ data: { fund_code: "B" } });
    const a = await fetchFundProfile("A");
    const b = await fetchFundProfile("B");
    expect(a.fund_code).toBe("A");
    expect(b.fund_code).toBe("B");
  });
});
