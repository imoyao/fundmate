/**
 * 经理评分可视化改造（2026-12-22，同日二次修订）——源码守卫。
 *
 * 改造要点：顶部两张 KPI（同类排名 / 超越同类）+ 六边形雷达（只画 6 能力）+
 * 子弹图明细，宽容器下雷达与子弹图并排。
 *
 * 这些都是「改回去也不会有人发现」的形态，钉成可执行判据防回退：
 * 1. KPI 只有两格：「综合评分」与「超越同类」是同一个 overall.percent，已删；
 * 2. 雷达 build 与 abilityDims 都排除 overall（结论层不是第 7 个能力方向）；
 * 3. 雷达 indicator 来自过滤后的 6 维，且有 50% 中位虚线环；
 * 4. 子弹图三档带 + 中位线 + 中心条宽度走 bulletBarPercent；
 * 5. 并排判据走容器查询（`@container`），不写裸媒体查询。
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const radar = read("../ManagerScoreRadar.vue");
const bullets = read("../ManagerScoreBullets.vue");
const score = read("../ManagerScore.vue");

describe("经理评分可视化改造（2026-12-22）", () => {
  it("KPI 只留两格：「综合评分」与「超越同类」同值，已删", () => {
    expect(radar).toContain("__kpi");
    expect(radar).toContain('v-if="overall"');
    // 上游没有 0~100 评分字段，不允许再把百分位说成「评分 / 综合评价结论」
    expect(radar).not.toContain("上游综合评价结论");
    // 数 KPI 格子本身（样式里的 &__kpi-cell 不算），必须是 2 格不是 3 格
    const kpiCells = (radar.match(/class="mgr-score-radar__kpi-cell"/g) ?? [])
      .length;
    expect(kpiCells).toBe(2);
    // 同一个 overall.percent 不许同时出现两种精度（96.3% / 96.33%）
    expect(radar).not.toMatch(/percentText\(overall\.percent,\s*1\)/);
    expect(radar).toContain("percentText(overall.percent, 2)");
  });

  it("宽容器并排用容器查询判定，不写裸媒体查询", () => {
    // 区块嵌在详情页卡片里，视口宽度 ≠ 容器宽度；用 @media 会在窄容器宽视口下排错。
    // 容器声明在父件（.mgr-score__cols），子件按名字 mgr-score 查询。
    expect(score).toContain("container-name: mgr-score");
    expect(radar).toContain("@container mgr-score");
    expect(radar).not.toMatch(/@media\s*\(width/);
  });

  it("两个栏块单列堆叠，不再宽屏并排（避免左长右短）", () => {
    // 并排时评分约 700px、画像约 380px，右侧下方空出一大片；单列流从结构上消除
    expect(score).not.toContain("repeat(auto-fit, minmax(320px, 1fr))");
    expect(score).toMatch(
      /&__cols\s*\{[^}]*grid-template-columns:\s*minmax\(0, 1fr\)/
    );
  });

  it("雷达只画 6 能力：build 与 abilityDims 都排除 overall", () => {
    // 有两处过滤：computed abilityDims 与 buildRadarOption 内部
    const filterCount = (radar.match(/key !== "overall"/g) ?? []).length;
    expect(filterCount).toBeGreaterThanOrEqual(2);
  });

  it("雷达标 50% 中位虚线环（splitNumber=4，第 2 条 dashed）", () => {
    expect(radar).toMatch(/splitNumber:\s*4/);
    expect(radar).toContain('"dashed"');
  });

  it("子弹图：三档带 + 中位线 + 中心条宽度走 bulletBarPercent", () => {
    expect(bullets).toContain("__band--weak");
    expect(bullets).toContain("__band--mid");
    expect(bullets).toContain("__band--strong");
    expect(bullets).toContain("__median");
    expect(bullets).toContain("bulletBarPercent(d.percent)");
    expect(bullets).toContain("bulletBand(d.percent)");
  });

  it("批次分档图例说明弱/中/优口径与中位线", () => {
    expect(bullets).toContain("同类中位 50%");
    expect(bullets).toContain("弱 &lt;50%");
  });
});
