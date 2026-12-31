import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

/**
 * 无归属组第 5 个出口「建清仓持仓并挂回」的接线守卫（净额 ≤ 0）。
 *
 * 为什么用源码断言：这条链路有三处**静默失效**，渲染断言都不报错。
 *
 * 1. `unownedOutcome` 判出 `settle` 后，`ReconItemAction` 若只渲染通用主按钮，
 *    点下去会走 `runUnownedPrimary`——它对 settle 没有任何分支，等于按钮点了没反应；
 * 2. 判据改成 settle、组件却没挂上 → 用户只看到原因、没有出口，退回死胡同；
 * 3. 撤销若漏掉，用户建错了只能去数据库改——写入必须自带回退。
 *
 * 所以这里钉住三件事：入口分派、三个端点都在 API 层、撤销存在。
 */
const read = (rel: string): string =>
  readFileSync(new URL(rel, import.meta.url), "utf8");

const apiSource = read("../../../../../../api/reconciliation.ts");
const actionSource = read("../ReconItemAction.vue");
const buttonSource = read("../DanglingRefSettleClearedButton.vue");
const batchDialogSource = read("../DanglingRefSettleClearedBatchDialog.vue");
const batchResultSource = read("../DanglingRefSettleClearedBatchResult.vue");
const indexSource = read("../../index.vue");
const domainsSource = read("../../composables/useWorkbenchDomains.ts");
const panelSource = read("../ReconStagePanel.vue");
const queueSourceSource = read("../../utils/reconQueue.ts");
const detailSource = read("../ReconQueueDetail.vue");

describe("建清仓持仓并挂回：入口与端点接线", () => {
  it("执行区按 settle 判据分派到专用组件，不走通用主按钮", () => {
    expect(actionSource).toContain("<DanglingRefSettleClearedButton");
    expect(actionSource).toContain('outcome === "settle"');
  });

  it("API 层三个端点齐全（预演 / 写入 / 撤销）", () => {
    expect(apiSource).toContain(
      '"/api/reconciliation/dangling-refs/unowned/settle-cleared/preview/"'
    );
    expect(apiSource).toContain(
      '"/api/reconciliation/dangling-refs/unowned/settle-cleared/"'
    );
    expect(apiSource).toContain(
      '"/api/reconciliation/dangling-refs/unowned/settle-cleared/undo/"'
    );
  });

  it("写入前先预演、写入后可撤销", () => {
    expect(buttonSource).toContain("previewSettleCleared(");
    expect(buttonSource).toContain("settleClearedUnowned(");
    expect(buttonSource).toContain("undoSettleCleared(");
  });
});

describe("批量补建已清仓持仓：入口与端点接线", () => {
  it("无归属阶段多组可处理时露出批量入口，弹窗挂在阶段面板上", () => {
    expect(panelSource).toContain("DanglingRefSettleClearedBatchDialog");
    expect(panelSource).toContain("批量补建已清仓持仓");
    expect(panelSource).toContain("settleCandidateCount");
  });

  it("API 层批量三端点齐全（预览 / 写入 / 撤销）", () => {
    expect(apiSource).toContain(
      '"/api/reconciliation/dangling-refs/unowned/settle-cleared-batch-preview/"'
    );
    expect(apiSource).toContain(
      '"/api/reconciliation/dangling-refs/unowned/settle-cleared-batch/"'
    );
    expect(apiSource).toContain(
      '"/api/reconciliation/dangling-refs/unowned/settle-cleared-batch-undo/"'
    );
  });

  it("批量弹窗先预览、写入带 confirm、写入后可撤销", () => {
    expect(batchDialogSource).toContain("previewSettleClearedBatch(");
    expect(batchDialogSource).toContain("settleClearedUnownedBatch(");
    expect(batchDialogSource).toContain("undoSettleClearedBatch(");
    expect(batchDialogSource).toContain("confirm: true");
  });
});

describe("补建已清仓持仓（#3962）：改名、去向引导与持久撤销", () => {
  it("按钮与结果说明不再像删除，并给出账本查看入口", () => {
    expect(buttonSource).toContain("补建已清仓持仓");
    expect(buttonSource).toContain("未删除任何交易");
    expect(buttonSource).toContain("去该账本查看");
    expect(buttonSource).toContain("settleClearedLedgerRoute(");
    expect(buttonSource).not.toContain(">记为已清仓<");
  });

  it("批量结果逐组展示账本 / 持仓编号与去账本查看，并提示关闭后仍可撤销", () => {
    expect(batchDialogSource).toContain("DanglingRefSettleClearedBatchResult");
    expect(batchResultSource).toContain("补建已清仓持仓");
    expect(batchResultSource).toContain("操作编号 #{{ row.log_id }}");
    expect(batchResultSource).toContain("去该账本查看");
    expect(batchResultSource).toContain("「已处理」");
    expect(batchResultSource).toContain("settleClearedLedgerRoute(");
  });

  it("历史查询端点在 API 层且带 /api 前缀，并接入刷新", () => {
    expect(apiSource).toContain(
      '"/api/reconciliation/dangling-refs/unowned/settle-cleared/history/"'
    );
    expect(apiSource).toContain("listSettleClearedHistory(");
    expect(domainsSource).toContain("listSettleClearedHistory()");
    expect(domainsSource).toContain("undoSettleClearedHistory");
    expect(domainsSource).toContain("settleHistory");
    expect(domainsSource).toContain("loadSettleHistory()");
  });

  it("撤销入口并入队列「已处理」段，不再占首屏常驻卡", () => {
    // 原 DanglingRefSettleClearedHistory 已删：历史项作为 done 队列项接入
    expect(indexSource).not.toContain("DanglingRefSettleClearedHistory");
    expect(indexSource).toContain("settleHistory: settleHistory.value");
    expect(indexSource).toContain('@settle-undo="undoSettleClearedHistory"');
    expect(queueSourceSource).toContain("settleClearedItem");
    expect(queueSourceSource).toContain('kind: "settleCleared"');
    expect(queueSourceSource).toContain("source.settleHistory");
    expect(detailSource).toContain("isSettleCleared");
    expect(detailSource).toContain(
      "@settle-undo=\"emit('settleUndo', $event)\""
    );
  });
});
