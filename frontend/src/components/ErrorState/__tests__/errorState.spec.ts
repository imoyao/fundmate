/**
 * ErrorState 通用错误态守卫（#3857）：
 *
 * 本组件由聚合页的 AggregationStateBlock 提升为全仓通用件（旧路径已删除，聚合页
 * 直接引用本组件），四处失败态（组合列表 / 盘点投资明细 / 快捷账户 / 产品详情）共用。
 * 回归形态三种：
 *   1. 有人另写一份错误态组件（自造第 N 份）——判据：四处都用本组件；
 *   2. 错误态丢失「重试」按钮 ——判据：kind=error 分支仍 emit retry；
 *   3. 硬编码颜色 / 把错误当空态 ——判据：全走语义令牌且错误态文案独立。
 *
 * 判据纪律：断言完整子串（含模板片段/属性名），不是裸标识符。
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const component = read("../index.vue");

// 三处整块失败态消费方（#3857）：错误态必须走本组件，不得回落成空态文案
const portfolioList = read("../../../views/asset/portfolio/index.vue");
const productDetail = read("../../../views/product/detail.vue");
const inventoryTable = read(
  "../../../views/asset/inventory/components/InvestmentPositionTable.vue"
);
// 表单字段内的账户选择：整块居中块塞进 el-form-item 观感不合适，用内联提示，
// 但同样必须区分「加载失败可重试」与「暂无账户」
const buyAccountField = read("../../QuickEntry/components/BuyAccountField.vue");

describe("ErrorState 通用错误态（#3857）", () => {
  it("错误态带重试按钮并 emit retry，空态不给重试", () => {
    expect(component).toContain("v-if=\"kind === 'error'\"");
    expect(component).toContain("@click=\"emit('retry')\"");
    expect(component).toContain("const emit = defineEmits<{ retry: [] }>()");
  });

  it("两态 icon 按 kind 分流，文案走 message + 可选 hint", () => {
    expect(component).toContain(
      'props.kind === "error" ? "ep:warning" : "ep:box"'
    );
    expect(component).toContain("{{ message }}");
    expect(component).toContain('v-if="hint"');
  });

  it("颜色全走语义令牌，无硬编码 hex（只扫 style 块，避开注释里的 issue 号）", () => {
    const styleBlock = component.slice(component.indexOf("<style"));
    expect(styleBlock).not.toMatch(/#[0-9a-fA-F]{3,8}\b/);
    expect(styleBlock).toContain("var(--text-secondary)");
    expect(styleBlock).toContain("var(--text-tertiary-ink)");
  });
});

describe("四处失败态接入（#3857）", () => {
  it("组合列表：失败走 ErrorState 错误态 + 重试，不再与空态共用文案", () => {
    expect(portfolioList).toContain(
      'import ErrorState from "@/components/ErrorState/index.vue"'
    );
    expect(portfolioList).toContain('kind="error"');
    expect(portfolioList).toContain('@retry="fetchList"');
    expect(portfolioList).toContain("listError");
  });

  it("产品详情：区分 404（未收录）与网络失败，后者走错误态可重试", () => {
    expect(productDetail).toContain(
      'import ErrorState from "@/components/ErrorState/index.vue"'
    );
    expect(productDetail).toContain("errorStatusOf(e) === 404");
    expect(productDetail).toContain("loadError");
    expect(productDetail).toContain('@retry="loadProduct"');
  });

  it("盘点投资明细：加载失败给错误态与重试，不静默成空表", () => {
    expect(inventoryTable).toContain(
      'import ErrorState from "@/components/ErrorState/index.vue"'
    );
    expect(inventoryTable).toContain('message="持仓明细加载失败"');
    expect(inventoryTable).toContain("@retry=\"emit('retry')\"");
  });

  it("快捷账户：失败提示「加载失败可重试」，不写成「暂无账户」", () => {
    expect(buyAccountField).toContain("账户列表加载失败");
    expect(buyAccountField).toContain("ledgersError");
    // 重试复用父层已有的 accounts-changed（父层本就据此重拉账户列表），不另开 emit
    expect(buyAccountField).toContain("@click=\"emit('accounts-changed')\"");
    expect(buyAccountField).toContain("暂无账户，点击右侧 + 按钮快速创建");
  });
});
