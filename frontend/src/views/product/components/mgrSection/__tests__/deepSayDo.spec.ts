/**
 * 「说与做」块（P2，#4037）——源码守卫。
 *
 * 这一块最容易退化的形态有三种，全都「改回去也不会有人发现」：
 *
 * 1. **把上游改写摘要当引句展示**：`manager_view` 是上游改写过的（实测不是季报子串），
 *    一旦与 `quote` 混为一谈，页面上的「引文」就无法在原文中定位，可复核性归零；
 * 2. **不可用时整块消失**：用户会以为这个功能不存在，而不是「这次没取到」；
 * 3. **出处标注被折叠掉**：那一行是数据来源声明，省略即失真。
 *
 * 另外钉住主组件的接线：P2 必须是**独立请求 + 独立三态**，不能并进深度分析那一个请求，
 * 否则上游抖动会把整张卡拖成「暂时取不到」。
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const block = read("../deep/DeepSayDo.vue");
const host = read("../ManagerDeepAnalysis.vue");
const api = read("../../../../../api/products/managerDeep.ts");

describe("DeepSayDo 引句与摘要分栏（#4037）", () => {
  it("引句走 quote，摘要走 statement，两者不共用渲染", () => {
    expect(block).toContain("node.quote");
    expect(block).toContain("node.statement");
    // 摘要必须显式标注是「原文原句」还是「改写」，不能与原句长得一样
    expect(block).toContain("statement_verbatim");
    expect(block).toMatch(/原文原句/);
    expect(block).toMatch(/改写/);
  });

  it("引句带命中词与不可定位原因，两个都给用户看", () => {
    expect(block).toContain("quote_matched");
    expect(block).toContain("quote_reason");
  });

  it("不可用时展示原因而不是整块消失", () => {
    expect(block).toMatch(/v-else class="dsay__hint"/);
    expect(block).toContain("block.reason");
  });

  it("页脚原样输出 source_note（来源声明不得省略或改写）", () => {
    expect(block).toContain("block.source_note");
  });

  it("三档标签各有独立样式，未知档不得借用「一致」的样式", () => {
    expect(block).toContain("is-consistent");
    expect(block).toContain("is-drift");
    expect(block).toContain("is-unknown");
    expect(block).toMatch(/return "is-unknown"/);
  });
});

describe("主组件接线：P2 独立请求、独立降级（#4037）", () => {
  it("走独立端点而不是并进深度分析聚合", () => {
    expect(host).toContain("getManagerSayDo");
    expect(api).toContain("/api/products/manager-say-do/");
    // 聚合结果类型里不应出现说与做字段（并进去就等于让整页依赖上游）
    expect(api).not.toMatch(
      /interface ManagerDeepAnalysisResult[\s\S]{0,2000}say_do/
    );
  });

  it("自带 loading / failure 状态，不复用聚合的那一套", () => {
    expect(host).toContain("sayDoLoading");
    expect(host).toContain("sayDoFailure");
    expect(host).toMatch(/classifyProPanelFailure/);
  });

  it("页尾补强制出处标注", () => {
    expect(host).toMatch(/sayDo\?\.source_note/);
  });
});
