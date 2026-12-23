/**
 * 事件提醒（#3982 基金经理变更）的**接线**回归。
 *
 * 这份功能的失败形态与 CNB #564 / #1684 同族：「写了但没接上」——接口在、组件在、
 * 单测全绿，用户却到不了。故这里钉的是四条接线，不重复测后端判据（后端在
 * `backend/tests/services/test_manager_change_alerts.py`）：
 *
 * 1. 速览抽屉：经理行**不再以「暂不支持提醒」结束**，而是给事件开关；
 * 2. 速览抽屉：开关失败要回滚，不能留下界面与后端不一致的状态；
 * 3. 提醒中心：家庭默认**并行**取事件口径，且只在取到时才写（否则会悄悄关掉它）；
 * 4. 提醒中心：事件行受 `available` 保护，不拿默认 false 冒充用户设置。
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const SRC = join(process.cwd(), "src");
const read = (rel: string) => readFileSync(join(SRC, rel), "utf-8");

const QUICK_VIEW_SECTION =
  "views/asset/watchlist/components/quickView/QuickViewAlertSection.vue";
const QUICK_VIEW_COMPOSABLE =
  "views/asset/watchlist/components/quickView/useQuickViewAlert.ts";
const FAMILY_CARD = "views/asset/alert-center/components/AlertFamilyCard.vue";
const ALERT_CENTER_COMPOSABLE =
  "views/asset/alert-center/composables/useAlertCenter.ts";

describe("事件提醒：速览抽屉", () => {
  it("经理行渲染事件开关，「暂不支持提醒」只留给既无报价又无事件的品类", () => {
    const comp = read(QUICK_VIEW_SECTION);
    expect(comp).toContain("supportsEvents");
    expect(comp).toContain("基金经理变更");
    // 那句提示必须同时受两个条件约束：少了 `!supportsEvents`，经理行会被它挡住
    expect(comp).toContain('v-if="!canAlert && !supportsEvents"');
  });

  it("开关一改即存，失败回滚成原值（不留不一致）", () => {
    const ts = read(QUICK_VIEW_COMPOSABLE);
    expect(ts).toContain("saveAlertEventTarget");
    expect(ts).toContain("getAlertEventTarget");
    // 回滚：catch 里把 is_active 写回 before
    expect(ts).toMatch(/catch[\s\S]{0,200}is_active = before/);
  });

  it("事件与阈值规则互不干扰：事件开关不参与 dirty / 保存按钮判定", () => {
    const ts = read(QUICK_VIEW_COMPOSABLE);
    // dirty 仍然只比对阈值表单（`isAlertDraftDirty(form, baseline)`）
    expect(ts).toContain("isAlertDraftDirty(form, baseline.value)");
    expect(ts).not.toMatch(/isAlertDraftDirty\([^)]*eventTarget/);
  });
});

describe("事件提醒：提醒中心家庭默认", () => {
  it("两套口径并行取，事件取不到不拖垮整页", () => {
    const ts = read(ALERT_CENTER_COMPOSABLE);
    expect(ts).toContain("getAlertEvents");
    expect(ts).toMatch(
      /Promise\.all\(\[[\s\S]{0,200}getAlertEvents\(\)\.catch/
    );
  });

  it("只在取到事件口径时才写（避免「本来开着」被默认 false 悄悄关掉）", () => {
    const ts = read(ALERT_CENTER_COMPOSABLE);
    expect(ts).toContain("updateAlertEvents");
    expect(ts).toMatch(
      /if \(family\.MANAGER_CHANGE\.available\) \{[\s\S]{0,200}updateAlertEvents/
    );
  });

  it("事件行受 available 保护，且既没有阈值也没有窗口输入框", () => {
    const card = read(FAMILY_CARD);
    expect(card).toContain("family.MANAGER_CHANGE.available");
    const row = card.match(
      /v-if="family\.MANAGER_CHANGE\.available"[\s\S]*?<\/div>/
    )?.[0];
    expect(row, "没找到事件行").toBeTruthy();
    expect(row).toContain("el-switch");
    expect(row).not.toContain("el-input-number");
  });
});
