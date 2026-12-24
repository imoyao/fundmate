/**
 * #3932：「忽略」的两种语义必须在界面上当场可选，且两处入口保持一致。
 *
 * 背景：后端早就支持 `is_permanent=true`（下期对账不再列出），前端唯一调用点却写死
 * `permanent:false`——用户只能每期重复点忽略，界面也从没说过「忽略还分两种」。
 *
 * 本用例钉四件事：
 * 1. 下拉项文案与判据集中在 `utils/ignoreAction.ts`（两处入口共用，不各写一份）；
 * 2. 选「以后都不提醒」先二次确认，确认后才发 `permanent=true`；取消什么都不做；
 * 3. 抽屉处理区与表格行内都挂同一个组件（否则同一操作在两张脸上语义不一致）；
 * 4. 事件链把第二个参数透传到 composable，最终写进 `ignoreDiscrepancy` 的 payload。
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import {
  IGNORE_OPTIONS,
  PERMANENT_IGNORE_TEXT,
  isPermanentIgnore,
  ignoredToastText
} from "../ignoreAction";

const here = resolve(__dirname, "..");
const read = (rel: string) => readFileSync(resolve(here, rel), "utf8");

const component = read("../components/ReconIgnoreAction.vue");
const itemAction = read("../components/ReconItemAction.vue");
const discTable = read("../components/DomainBDiscTable.vue");
const queueDetail = read("../components/ReconQueueDetail.vue");
const composable = read("../composables/useWorkbenchDomains.ts");

describe("#3932 忽略的两档语义（判据与文案）", () => {
  it("下拉只有两项：忽略本期 / 以后都不提醒，且顺序稳定", () => {
    expect(IGNORE_OPTIONS.map(o => o.command)).toEqual([
      "temporary",
      "permanent"
    ]);
    expect(IGNORE_OPTIONS[0].label).toContain("忽略本期");
    expect(IGNORE_OPTIONS[1].label).toContain("以后都不提醒");
  });

  it("只有 permanent 写永久；永久文案说清后果且提到可撤销", () => {
    expect(isPermanentIgnore("permanent")).toBe(true);
    expect(isPermanentIgnore("temporary")).toBe(false);
    expect(PERMANENT_IGNORE_TEXT).toContain("不再列出");
    expect(PERMANENT_IGNORE_TEXT).toContain("撤销");
  });

  it("两种语义的成功提示不同（永久不能说成「已忽略」）", () => {
    expect(ignoredToastText(false)).toBe("已忽略该差异");
    expect(ignoredToastText(true)).toContain("以后不再提醒");
    expect(ignoredToastText(true)).not.toBe(ignoredToastText(false));
  });
});

describe("#3932 组件与事件链（防回潮）", () => {
  it("下拉项从 IGNORE_OPTIONS 渲染，不各写一份文案", () => {
    expect(component).toContain('v-for="option in IGNORE_OPTIONS"');
  });

  it("永久必须先二次确认，确认后才 emit(true)；取消不发事件", () => {
    expect(component).toContain("ElMessageBox.confirm(");
    expect(component).toContain("PERMANENT_IGNORE_TITLE");
    expect(component).toContain('emit("ignore", true)');
    // 取消分支直接 return，不能顺流落到 emit
    expect(component).toMatch(/catch\s*\{\s*return;/);
    // 临时档不弹确认，直接 emit(false)
    expect(component).toContain('emit("ignore", false)');
  });

  it("两个入口都挂同一个组件（抽屉处理区 + 表格行内）", () => {
    expect(itemAction).toContain(
      'import ReconIgnoreAction from "./ReconIgnoreAction.vue"'
    );
    expect(itemAction).toContain('<ReconIgnoreAction v-if="discRow"');
    // 抽屉里不再有「忽略这条」的普通按钮（否则会出现两个语义不同的忽略）
    expect(itemAction).not.toContain('label: "忽略这条"');

    expect(discTable).toContain(
      'import ReconIgnoreAction from "./ReconIgnoreAction.vue"'
    );
    expect(discTable).toContain("<ReconIgnoreAction");
    expect(discTable).toContain('size="small"');
  });

  it("事件链把 permanent 透传到 composable（三处转发不能只传 $event）", () => {
    // ReconQueueDetail 的 3 处差异转发都是双参
    const twoArg = queueDetail.match(
      /@ignore="\(row, permanent\) => emit\('ignore', row, permanent\)"/g
    );
    expect(twoArg).toHaveLength(3);
    expect(queueDetail).not.toContain("@ignore=\"emit('ignore', $event)\"");
    // 中间层 emit 类型带第二参数，composable 透传进 payload
    expect(queueDetail).toContain(
      "ignore: [row: DiscrepancyItem, permanent?: boolean];"
    );
    expect(composable).toContain("permanent = false");
    expect(composable).toContain("ignoreDiscrepancy(row.id, { permanent })");
    expect(composable).toContain("ignoredToastText(permanent)");
  });
});
