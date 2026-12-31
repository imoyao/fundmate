/**
 * 持仓穿透对照（#4041）+ 可变口径（#4042）——源码守卫。
 *
 * 这两块最容易退化的形态都「改回去没人发现」：
 *
 * 1. 缺行情的行显示 0 或直接消失 → 用户以为这只股票「没涨没跌」/ 没持仓；
 * 2. 集中度趋势不标披露口径 → `top10`（10 只）与 `full`（几十只）混成一条看不出差别的线；
 * 3. 前端硬编码指数代码 → 换腿注册表一改，页面与后端口径就对不上；
 * 4. 收缩区间写进结论 → 那个拍脑袋的 5% 先验会直接决定档位。
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const holdings = read("../deep/DeepHoldings.vue");
const host = read("../ManagerDeepAnalysis.vue");
const subjectBar = read("../deep/DeepSubjectBar.vue");
const factor = read("../deep/DeepFactor.vue");
const api = read("../../../../../api/products/managerDeep.ts");

describe("DeepHoldings（#4041）", () => {
  it("走详情页表格约定", () => {
    expect(holdings).toContain("detail-table");
    expect(holdings).toContain("detail-table__num");
  });

  it("缺行情显示原因而不是 0 或空白", () => {
    expect(holdings).toContain("item.quote.reason");
    expect(holdings).toContain("缺行情");
    expect(holdings).not.toMatch(/quote\.return_pct\s*\?\?/);
  });

  it("涨跌用项目语义色（红涨绿跌）", () => {
    expect(holdings).toContain("--color-rise-ink");
    expect(holdings).toContain("--color-fall-ink");
  });

  it("集中度每个点标披露口径与覆盖只数", () => {
    expect(holdings).toContain("p.basis");
    expect(holdings).toContain("p.stock_count");
  });

  it("条形几何走纯函数（可单测），不在模板里现算", () => {
    expect(holdings).toContain("concentrationBarPercent");
    expect(holdings).not.toMatch(/width:\s*`\$\{.*\/\s*maxRatio/);
  });

  it("块级覆盖率与口径说明都要露出", () => {
    expect(holdings).toContain("quote_coverage");
    expect(holdings).toContain("basis_note");
    expect(holdings).toContain("skipped_periods");
  });
});

describe("持仓穿透现有数据版（行情回填前）", () => {
  it("半截行情列不展示，开关留待日线回填后打开", () => {
    expect(holdings).toContain("QUOTE_COMPARE_ENABLED = false");
    expect(holdings).toContain('v-if="showQuotes"');
    expect(holdings).toContain("同期涨幅待行情补齐");
  });

  it("available 分支不复读后端的缺行情长句", () => {
    const availableBranch = holdings.split("<template v-else>")[1] ?? "";
    expect(availableBranch).not.toContain("block.reason");
    expect(availableBranch).not.toContain("coverageText");
    expect(availableBranch).not.toContain("report_date");
  });

  it("占净值条与数字同行，几何走纯函数", () => {
    expect(holdings).toContain("itemBarWidth");
    expect(holdings).toContain("dhold__ratio-track");
    expect(holdings).toContain("dhold__ratio-value");
  });

  it("未计入趋势的期次折叠，不常驻审计日志", () => {
    expect(holdings).toMatch(/<details[^>]*class="dhold__skipped"/);
  });
});

describe("可变口径（#4042）", () => {
  it("腿选项来自后端注册表，前端不硬编码指数代码", () => {
    expect(host).toContain("legs_options");
    expect(host).toContain("legsOptions");
    for (const code of [
      "399372",
      "399373",
      "8841431",
      "885001",
      "000905",
      "399006"
    ]) {
      expect(host).not.toContain(code);
      expect(api).not.toContain(code);
    }
  });

  it("切换腿会带上参数重取（不同口径走不同指纹）", () => {
    expect(host).toContain("legs: legsKey.value");
    expect(host).toContain("onLegsChange");
    expect(api).toMatch(/legs\?:\s*string/);
  });

  it("页面说明当前是哪套对比方案（说明收进问号，不露内部行话）", () => {
    expect(subjectBar).toContain("legsTip");
    expect(subjectBar).toContain("plainBasisText");
    expect(subjectBar).toContain("对比基准");
    for (const jargon of ["因子腿", "市场腿", "小盘腿", "成长价值腿"]) {
      expect(subjectBar).not.toContain(jargon);
      expect(host).not.toContain(jargon);
    }
  });

  it("算法版本与缓存命中不展示给普通用户", () => {
    expect(host).not.toContain("algo_version");
    expect(host).not.toContain("命中缓存");
    expect(subjectBar).not.toContain("algo_version");
    expect(subjectBar).not.toContain("命中缓存");
  });

  it("收缩区间标明「不参与结论」", () => {
    expect(factor).toContain("shrinkage");
    expect(factor).toContain("区间跨 0");
    expect(factor).toContain("不参与结论");
  });
});
