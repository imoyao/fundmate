/**
 * 组合详情子区块失败态守卫（#3860）。
 *
 * 回归形态：关联账户 / 持仓接口失败时静默置空数组，界面渲染成「暂无账户 / 暂无持仓」，
 * 用户以为组合被解绑或被清空。判据：
 *   1. composable 暴露 linkedLedgersError / holdingsError，catch 时置位（非清空表达失败）；
 *   2. 账户失败连带 holdingsError（持仓无从归属，不能误显无持仓）；
 *   3. 两个卡片用 error prop + ErrorState 渲染错误态并 emit retry；
 *   4. 页面把 error / retry 接上。
 *
 * 判据纪律：断言完整子串，不是裸标识符。
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const data = read("../usePortfolioDetailData.ts");
const page = read("../../detail.vue");
const ledgersCard = read("../PortfolioLinkedLedgersCard.vue");
const holdingsCard = read("../PortfolioHoldingsCard.vue");

describe("组合详情子区块失败态（#3860）", () => {
  it("composable 暴露并置位两处子数据错误态", () => {
    expect(data).toContain("const linkedLedgersError = ref(false)");
    expect(data).toContain("const holdingsError = ref(false)");
    expect(data).toContain("linkedLedgersError.value = true");
    expect(data).toContain("holdingsError.value = true");
  });

  it("账户失败连带持仓错误（持仓无从归属，不误显无持仓）", () => {
    expect(data).toContain(
      "// 账户取不到 ⇒ 持仓无从归属，一并标记，避免误显「无持仓」"
    );
  });

  it("关联账户卡片：error 时渲染 ErrorState 并 emit retry", () => {
    expect(ledgersCard).toContain(
      'import ErrorState from "@/components/ErrorState/index.vue"'
    );
    expect(ledgersCard).toContain('v-if="error"');
    expect(ledgersCard).toContain("@retry=\"emit('retry')\"");
    expect(ledgersCard).toContain(
      "暂无账户关联此组合，请在账户编辑中选择关联。"
    );
  });

  it("持仓卡片：error 时渲染 ErrorState 并 emit retry", () => {
    expect(holdingsCard).toContain(
      'import ErrorState from "@/components/ErrorState/index.vue"'
    );
    expect(holdingsCard).toContain('message="持仓明细加载失败"');
    expect(holdingsCard).toContain("@retry=\"emit('retry')\"");
  });

  it("页面把两处 error / retry 接到卡片", () => {
    expect(page).toContain(':error="holdingsError"');
    expect(page).toContain(':error="linkedLedgersError"');
    expect(page).toContain('@retry="fetchHoldings"');
    expect(page).toContain('@retry="fetchLinkedLedgers"');
  });
});
