import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

/**
 * 无归属组「核对并挂回」的接线守卫 + 二次确认的信息层级守卫。
 *
 * 为什么用源码断言：这条链路有三处**静默失效**，渲染断言都不报错。
 *
 * 1. `unownedOutcome` 判出 `wait` 后，若执行区仍只渲染通用主按钮，点下去只会
 *    走 `runUnownedPrimary` 的补字段 / 重建分支——等于按钮点了没反应；
 * 2. 弹窗挂在 `ReconStagePanel` 上（弹窗归域 F 阶段面板持有），若忘了接
 *    `@reattach`，事件无人监听，同样是死按钮；
 * 3. 弹窗若退回 `ElMessageBox` 拼字符串，用户读不出「这一按会发生什么」
 *    （2026-12-14 用户截图），而单测与 e2e 都不会红。
 *
 * 所以这里钉住四件事：出口分派、面板接线、两个端点在弹窗里、文案不再走消息框。
 */
const read = (rel: string): string =>
  readFileSync(new URL(rel, import.meta.url), "utf8");

const actionSource = read("../ReconItemAction.vue");
const panelSource = read("../ReconStagePanel.vue");
const detailSource = read("../ReconQueueDetail.vue");
const dialogSource = read("../UnownedReattachDialog.vue");
const composableSource = read("../../composables/useUnownedReattach.ts");

describe("核对并挂回：出口与接线", () => {
  it("执行区把 wait 出口交给域 F 阶段面板，不自行消化", () => {
    expect(actionSource).toContain(
      'onReattach: group => emit("reattach", group)'
    );
    expect(composableSource).toContain('outcome === "wait"');
  });

  it("阶段面板接住 reattach 并挂上弹窗", () => {
    expect(panelSource).toContain('@reattach="openReattach"');
    expect(panelSource).toContain("<UnownedReattachDialog");
  });

  it("弹窗自带预览与写入两个端点，且挂到 body（抽屉淡化层会把它压成 30%）", () => {
    expect(dialogSource).toContain("previewUnownedReattach(");
    expect(dialogSource).toContain("reattachUnowned(");
    expect(dialogSource).toContain("append-to-body");
  });

  it("确认不再是 ElMessageBox 的字符串拼接：数字进事实格，正文只说结论", () => {
    // 只看脚本段：模板顶部的注释会解释「旧实现是 ElMessageBox」，那不是代码
    const script = dialogSource.slice(dialogSource.indexOf("<script"));
    expect(script).not.toContain("ElMessageBox");
    expect(dialogSource).toContain("ura__facts");
    // 不自洽时「取消」保持中性：危险动作不该被刷成默认落点
    expect(dialogSource).not.toContain("cancelButtonClass");
  });
});

describe("返回阶段列表：只留一处，且在区块标题的操作槽", () => {
  it("聚焦时抽屉不再重复渲染「处理动作」标题", () => {
    expect(detailSource).toContain(
      'v-if="!isStageNav && !focusItem && showItemAction"'
    );
  });

  it("返回控件由阶段面板画在 SectionHeader 里，不是标题下的裸文字按钮", () => {
    expect(panelSource).toContain("返回阶段列表");
    expect(panelSource).toContain("<template #action>");
    expect(panelSource).not.toContain("recon-stage__back");
  });
});
