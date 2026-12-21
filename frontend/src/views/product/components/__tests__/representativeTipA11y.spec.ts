/**
 * 代表作口径问号（#1864）的三条判据（PR #1869 评审 P2 / P3）——源码守卫。
 *
 * 这三条都是「改回去也不会有人发现」的形态，故钉成可执行判据：
 *
 * 1. **焦点环**：`ProductFundSection.vue` 的「代表作」小标有 `tabindex="0"`，
 *    但首版样式漏了 `:focus-visible`（同 PR 另外三枚问号都有）⇒ 键盘用户 Tab 到它
 *    既看不到焦点、也拿不到口径。
 * 2. **focus 触发**：`el-tooltip` 的 `trigger` 默认只有 `hover`（EP 2.14 实测：
 *    `whenTrigger(trigger, "focus", onOpen)` 只在 trigger 含 "focus" 时才挂 onFocus）
 *    ⇒ 口径放悬停就必须显式带上 `hover` + `focus`，否则聚焦不弹。
 * 3. **问号配色**：三枚新问号首版用 `--text-tertiary`（白底 3.69:1），
 *    而全站问号基线 `SectionHeader.__info` 用 `--text-tertiary-ink`（5.34:1）
 *    ——同一枚图标不该两种深浅。
 *
 * 另钉一条口径来源：基金页小标的悬停文案读后端下发的 `representative_basis`，
 * 前端常量只做老接口兜底（否则后端改口径时经理页会变、基金页不变）。
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const fund = read("../ProductFundSection.vue");
const metricCard = read("../../../../components/MetricCard/index.vue");
const mgrBase = read("../mgrSection/_mgr-base.scss");
const mgrRep = read("../mgrSection/ManagerRepresentative.vue");
const quickView = read(
  "../../../asset/watchlist/components/quickView/QuickViewManagerSection.vue"
);

/** 去掉注释再判（注释里写着「--text-tertiary 只有 3.69:1」是在解释，不是规则） */
const strip = (text: string) =>
  text.replace(/\/\*[\s\S]*?\*\//g, "").replace(/<!--[\s\S]*?-->/g, "");

const code = {
  fund: strip(fund),
  metricCard: strip(metricCard),
  mgrBase: strip(mgrBase),
  mgrRep: strip(mgrRep),
  quickView: strip(quickView)
};

/**
 * 取 `selector { ... }` 的**整段**（按花括号配对，含嵌套块）。
 *
 * ⚠️ 不能用 `[\s\S]*?` 匹配到第一处 `&:focus-visible`：那会跨出本选择器，
 * 命中下面 `.fund-section__manager-link` 的焦点环 —— 于是「漏了焦点环」这条
 * 判据在**没改的代码上也是绿的**（实测踩过）。花括号配对把范围钉死在本选择器内。
 */
function blockOf(src: string, selector: string): string {
  const esc = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const m = src.match(new RegExp(`${esc}\\s*\\{`));
  expect(m, `找不到 ${selector} 的样式块`).not.toBeNull();
  const start = m!.index! + m![0].length - 1;
  let depth = 0;
  for (let i = start; i < src.length; i += 1) {
    if (src[i] === "{") depth += 1;
    else if (src[i] === "}") {
      depth -= 1;
      if (depth === 0) return src.slice(start, i + 1);
    }
  }
  throw new Error(`${selector} 的样式块花括号未闭合`);
}

describe("代表作小标焦点环（#1869 P2）", () => {
  it("fund-section__rep 必须有 :focus-visible 焦点环", () => {
    const block = blockOf(code.fund, ".fund-section__rep");
    expect(block).toContain("&:focus-visible");
    expect(block).toContain("outline: 2px solid var(--brand-700)");
    expect(block).toContain("outline-offset: 2px");
  });
});

describe("口径 tooltip 的 focus 触发（#1869 P2）", () => {
  const sources: Array<[string, string]> = [
    ["ProductFundSection 代表作小标", code.fund],
    ["MetricCard 问号", code.metricCard],
    ["ManagerRepresentative 问号", code.mgrRep],
    ["QuickViewManagerSection 问号", code.quickView]
  ];

  it.each(sources)("%s 的 el-tooltip 显式带 focus 触发", (_name, src) => {
    // EP 的 trigger 可以是数组；判据只认「含 focus」这一件事，不拟合写法顺序
    expect(src).toMatch(/:trigger="\[[^\]]*['"]focus['"][^\]]*\]"/);
  });
});

describe("问号配色对齐全站基线（#1869 P3）", () => {
  it("MetricCard.__tip / mgr-section__rep-tip / qvm-tip 都用 --text-tertiary-ink", () => {
    const blocks = [
      blockOf(code.metricCard, "&__tip"),
      blockOf(code.mgrBase, "&__rep-tip"),
      blockOf(code.quickView, ".qvm-tip")
    ];
    for (const b of blocks) {
      expect(b).toContain("color: var(--text-tertiary-ink)");
      expect(b).not.toMatch(/color:\s*var\(--text-tertiary\)\s*;/);
    }
  });
});

describe("基金页小标口径来源（#1869 P3）", () => {
  it("悬停文案读后端 representative_basis，常量只作兜底", () => {
    expect(code.fund).toMatch(
      /:content="[^"]*representative_basis[^"]*REPRESENTATIVE_TIP[^"]*"/
    );
  });
});

describe("代表作副标字段名（#1869 合入后 vue-tsc 报 TS2339）", () => {
  /**
   * 首版 `ManagerIdentity.vue` 的副标读 `rep.fund_variety`，而 `ManagerRepresentative`
   * 出参里那个键叫 `fund_type`（后端 `build_manager_representative` 给的就是它）——
   * 合并 #1868 时带入，`pnpm typecheck` 报 TS2339，而 vitest/eslint 都不看类型，
   * 只有 `vue-tsc` 能发现。
   *
   * **#1871 已把那张 MetricCard 整块删掉**（与 `ManagerRepresentative.vue` 重复：
   * 同一页出现两处「代表作」）⇒ 判据随之落到真正消费它的组件上。
   */
  const identity = strip(read("../mgrSection/ManagerIdentity.vue"));
  const rep = strip(read("../mgrSection/ManagerRepresentative.vue"));
  const contract = read("../../../../api/products/manager.ts");

  it("ManagerRepresentative 契约里有 fund_type", () => {
    expect(contract).toMatch(
      /export interface ManagerRepresentative \{[\s\S]*fund_type:/
    );
  });

  it("代表作区块读 fund_type，不是不存在的 fund_variety", () => {
    expect(rep).toContain("representative.fund_type");
    expect(rep).not.toContain("fund_variety");
  });

  it("ManagerIdentity 不再画第二处代表作（#1871 去重）", () => {
    expect(identity).not.toContain("representative");
    expect(identity).not.toContain("fund_variety");
  });
});
