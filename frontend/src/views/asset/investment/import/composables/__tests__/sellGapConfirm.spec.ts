import { describe, it, expect, vi, beforeEach } from "vitest";
import { checkSellGaps } from "@/api/importer";
import { submitVenueTransfer } from "@/api/positions";
import { useSellGapConfirm } from "../useSellGapConfirm";
import type { SellGapProposal } from "@/api/importer";

vi.mock("@/api/importer", () => ({ checkSellGaps: vi.fn() }));
vi.mock("@/api/positions", () => ({ submitVenueTransfer: vi.fn() }));
vi.mock("@/utils/idempotency", () => ({
  genIdempotencyKey: () => "test-idem-key"
}));
vi.mock("element-plus", () => ({
  ElMessage: { warning: vi.fn(), error: vi.fn(), success: vi.fn() }
}));

const proposal = (over: Partial<SellGapProposal> = {}): SellGapProposal => ({
  index: 0,
  symbol: "161715",
  exchange_symbol: "SZ161715",
  name: "大宗商品LOF",
  ledger_id: 12,
  sell_date: "2026-02-25",
  sell_quantity: 390,
  gap: 390,
  otc_position_id: 1048,
  otc_quantity: 390,
  transfer_quantity: 390,
  short_by: 0,
  reason: "no_exchange_buy",
  suggested_transfer_date: "2026-02-24",
  today: "2026-12-06",
  ...over
});

const rows = [{ symbol: "SZ161715", op_type: "sell", quantity: 390 }];

describe("useSellGapConfirm：提交前的三种人选择不能混成一个", () => {
  beforeEach(() => {
    vi.mocked(checkSellGaps).mockReset();
    vi.mocked(submitVenueTransfer).mockReset();
  });

  it("没有提案 → 直接放行，不弹框", async () => {
    vi.mocked(checkSellGaps).mockResolvedValue({
      data: { proposals: [], as_of: "2026-12-06" }
    } as never);

    const gap = useSellGapConfirm();
    await expect(gap.guardBeforeImport(rows)).resolves.toBe(true);
    expect(gap.visible.value).toBe(false);
    expect(submitVenueTransfer).not.toHaveBeenCalled();
  });

  it("关掉弹窗 = 不导入（不能读成「同意照原样导入」）", async () => {
    vi.mocked(checkSellGaps).mockResolvedValue({
      data: { proposals: [proposal()], as_of: "2026-12-06" }
    } as never);

    const gap = useSellGapConfirm();
    const pending = gap.guardBeforeImport(rows);
    await Promise.resolve();
    expect(gap.visible.value).toBe(true);
    gap.abort();

    await expect(pending).resolves.toBe(false);
    expect(submitVenueTransfer).not.toHaveBeenCalled();
  });

  it("「照原样导入」= 放行但不补腿", async () => {
    vi.mocked(checkSellGaps).mockResolvedValue({
      data: { proposals: [proposal()], as_of: "2026-12-06" }
    } as never);

    const gap = useSellGapConfirm();
    const pending = gap.guardBeforeImport(rows);
    await Promise.resolve();
    gap.proceedAsIs();

    await expect(pending).resolves.toBe(true);
    expect(submitVenueTransfer).not.toHaveBeenCalled();
  });

  it("确认补腿 → 用用户填的日期与缺口份额调真实转托管", async () => {
    vi.mocked(checkSellGaps).mockResolvedValue({
      data: { proposals: [proposal({ short_by: 90 })], as_of: "2026-12-06" }
    } as never);
    vi.mocked(submitVenueTransfer).mockResolvedValue({
      data: { link_group_id: "g", group_no: "1" }
    } as never);

    const gap = useSellGapConfirm();
    const pending = gap.guardBeforeImport(rows);
    await Promise.resolve();
    // 用户在弹窗里把到账日改成 2-20（确认时随事件带出）
    await gap.confirmAndTransfer(["2026-02-20"]);

    await expect(pending).resolves.toBe(true);
    expect(submitVenueTransfer).toHaveBeenCalledWith(
      1048,
      expect.objectContaining({
        to_venue: "EXCHANGE",
        quantity: 390,
        trade_date: "2026-02-20",
        ledger_id: 12
      })
    );
  });

  it("转托管失败 → 不放行（避免只转一半又照常导入）", async () => {
    vi.mocked(checkSellGaps).mockResolvedValue({
      data: { proposals: [proposal()], as_of: "2026-12-06" }
    } as never);
    vi.mocked(submitVenueTransfer).mockRejectedValue(new Error("boom"));

    const gap = useSellGapConfirm();
    const pending = gap.guardBeforeImport(rows);
    await Promise.resolve();
    await gap.confirmAndTransfer([]);

    await expect(pending).resolves.toBe(false);
  });

  it("检查接口失败 → 放行但明确告警（兜底是增值行为，不能拦住整批导入）", async () => {
    vi.mocked(checkSellGaps).mockRejectedValue(new Error("network"));

    const gap = useSellGapConfirm();
    await expect(gap.guardBeforeImport(rows)).resolves.toBe(true);
  });
});
