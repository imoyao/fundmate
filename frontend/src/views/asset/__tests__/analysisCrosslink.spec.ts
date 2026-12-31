/**
 * 复盘页跨页入口守卫（#3840）。
 *
 * node 环境不挂载组件（项目单测范式），用源码断言钉住三条契约：
 * 1. 两个入口 URL 精确，且都不带 query（复盘页无单一标的焦点，带 symbol 等于编造定位上下文）。
 * 2. 按钮走胶囊语言（crosslink-pill），不是裸文字按钮（#1600 反馈「不像按钮、不统一」）。
 * 3. 父页以 1 行组件调用替换原 12 行 crosslink，且不再持有 router（否则 eslint 未使用变量）。
 *
 * 断言完整子串 / 完整正则，不用裸标识符（AGENTS「正则/字符串类判据」）。
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const crosslink = read("../components/AnalysisCrosslink.vue");
const page = read("../IntelligentAnalysis.vue");

// 去掉注释，避免注释里的路线回顾喂假绿
const stripped = (src: string) =>
  src.replace(/<!--[\s\S]*?-->/g, "").replace(/^\s*\/\/.*$/gm, "");

describe("复盘页跨页入口（#3840）", () => {
  it("两个入口 URL 精确，且 router.push 不带 query", () => {
    const body = stripped(crosslink);
    expect(body).toContain('router.push("/panorama")');
    expect(body).toContain('router.push("/asset/strategies")');
    expect(body).not.toMatch(/router\.push\(\s*\{[^}]*query/);
    expect(body).not.toMatch(/router\.push\(["'][^"']*\?/);
  });

  it("入口按钮走 28px 描边胶囊，不是裸文字按钮", () => {
    const body = stripped(crosslink);
    expect(body).toContain("crosslink-pill");
    expect(body).toContain("border-radius: var(--radius-pill)");
    expect(body).toContain("border: 1px solid var(--border-default)");
    expect(body).not.toMatch(/<el-button\b/);
  });

  it("文案只做导航，不留解释句且无装饰性破折号", () => {
    const body = stripped(crosslink);
    expect(body).toContain("大类构成、账户拆解");
    expect(body).toContain("策略诊断、目标配比");
    // 口径说明由策略配置页卡外注记承担（strategy-config.spec.ts），不在指路条里复述
    expect(body).not.toContain("家庭级口径");
    expect(body).not.toContain("表现从哪来");
    expect(body).not.toMatch(/——|—/);
  });

  it("父页以组件调用替换旧 crosslink，且不再持有 router", () => {
    expect(page).toContain("<AnalysisCrosslink />");
    expect(page).toContain(
      'import AnalysisCrosslink from "./components/AnalysisCrosslink.vue"'
    );
    expect(page).not.toContain("useRouter");
    expect(page).not.toContain('router.push("/panorama")');
    expect(page).not.toContain("analysis-crosslink");
  });
});
