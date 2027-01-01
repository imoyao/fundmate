/**
 * #4214 第 3 层：同名身份候选轻量裁决入口的判据。
 *
 * 钉四件事：
 * 1. 触发入口只在存在 pending 候选时渲染（零噪音），挂在经理报告页页头 action；
 * 2. 证据解析如实反映后端字段，评分只作排序参考、绝不自动合并；
 * 3. 确认/否决分别调对应 API，成功后从列表移除；失败不改列表并给出错误；
 * 4. 不可逆操作经 ElMessageBox 二次确认后才提交。
 *
 * vitest 跑 node 环境：composable 用 effectScope 包住并在用例结束释放，
 * `onMounted` 桩成空实现，避免无组件实例时的 Vue 警告。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { effectScope, type EffectScope } from "vue";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import type { IdentityCandidateGroup } from "@/api/products/managerCareer";

vi.mock("vue", async () => {
  const actual = await vi.importActual<typeof import("vue")>("vue");
  return { ...actual, onMounted: vi.fn() };
});

const getCandidates = vi.fn();
const confirmLink = vi.fn();
const rejectLink = vi.fn();
vi.mock("@/api/products/managerCareer", () => ({
  getManagerCareerCandidates: (...args: unknown[]) => getCandidates(...args),
  confirmManagerCareerLink: (...args: unknown[]) => confirmLink(...args),
  rejectManagerCareerLink: (...args: unknown[]) => rejectLink(...args)
}));

import {
  evidenceViewOf,
  useManagerIdentityDecision
} from "../composables/useManagerIdentityDecision";

const group: IdentityCandidateGroup = {
  id: 109,
  group_key: "李睿|aaaaaa,bbbbbb",
  name: "李睿",
  mgr_codes: ["aaaaaa", "bbbbbb"],
  score: 0.3,
  status: "pending",
  evidence: {
    name: "李睿",
    same_company: false,
    shared_funds: [],
    overlapping: false,
    conflict_signal: false,
    managers: [
      {
        mgr_code: "aaaaaa",
        company_name: "博时基金",
        appointment_date: "2020-01-01",
        em_manager_id: null,
        person_id: null
      },
      {
        mgr_code: "bbbbbb",
        company_name: "尚正基金",
        appointment_date: "2023-05-01",
        em_manager_id: null,
        person_id: null
      }
    ]
  },
  decided_by: null,
  decided_at: null,
  note: null
};

let scope: EffectScope;
beforeEach(() => {
  scope = effectScope();
  getCandidates.mockReset();
  confirmLink.mockReset();
  rejectLink.mockReset();
  getCandidates.mockResolvedValue({ data: [group] });
  confirmLink.mockResolvedValue({ data: {} });
  rejectLink.mockResolvedValue({ data: {} });
});
afterEach(() => scope.stop());

describe("同名身份裁决 composable", () => {
  it("证据解析如实反映后端字段，缺证据不补造", () => {
    const view = evidenceViewOf(group);
    expect(view.sameCompany).toBe(false);
    expect(view.sharedFunds).toEqual([]);
    expect(view.overlapping).toBe(false);
    expect(view.conflictSignal).toBe(false);
    expect(view.managers.map(m => m.companyName)).toEqual([
      "博时基金",
      "尚正基金"
    ]);
    expect(evidenceViewOf({ ...group, evidence: null }).managers).toEqual([]);
  });

  it("加载 pending 候选后 confirm 调确认接口并移出列表", async () => {
    const state = scope.run(() => useManagerIdentityDecision())!;
    await state.load();
    expect(getCandidates).toHaveBeenCalledWith(undefined, "pending");
    expect(state.groups.value).toHaveLength(1);

    expect(
      await state.decide("confirm", group, "  同名不同公司，人工核对  ")
    ).toBe(true);
    expect(confirmLink).toHaveBeenCalledWith({
      candidate_id: 109,
      note: "同名不同公司，人工核对"
    });
    expect(state.groups.value).toEqual([]);
  });

  it("reject 调否决接口；失败时保留候选且给出错误", async () => {
    const state = scope.run(() => useManagerIdentityDecision())!;
    await state.load();
    expect(await state.decide("reject", group)).toBe(true);
    expect(rejectLink).toHaveBeenCalledWith({
      candidate_id: 109,
      note: undefined
    });
    expect(state.groups.value).toEqual([]);

    getCandidates.mockResolvedValue({ data: [group] });
    await state.load();
    rejectLink.mockRejectedValueOnce(new Error("401"));
    expect(await state.decide("reject", group)).toBe(false);
    expect(state.groups.value).toHaveLength(1);
    expect(state.error.value).toContain("否决失败");
  });
});

describe("裁决入口接线", () => {
  const read = (rel: string) =>
    readFileSync(join(process.cwd(), "src/views/manager", rel), "utf8");
  const dialog = read("components/ManagerIdentityDecisionDialog.vue");
  const report = read("report.vue");

  it("无 pending 候选时不渲染触发按钮，评分仅作参考且操作需二次确认", () => {
    expect(dialog).toContain('v-if="groups.length"');
    expect(dialog).toContain("绝不自动合并");
    expect(dialog).toContain("ElMessageBox.confirm");
    expect(dialog).toContain("useManagerIdentityDecision");
    expect(dialog).toContain("submit('confirm', group)");
    expect(dialog).toContain("submit('reject', group)");
  });

  it("弹窗正文不展示内部 mgr_code：候选按「候选 N」+ 公司 / 任职 / 官方 ID 区分", () => {
    // 正文不渲染 mgrCode 插值；`:key="m.mgrCode"` 只作 v-for 内部标识（非展示用途），允许保留
    expect(dialog).not.toMatch(/\{\{\s*m\.mgrCode\s*\}\}/);
    expect(dialog).not.toContain("mgr_codes.join");
    // 二次确认文案按「姓名 + 候选数量」表述，不列内部编码
    expect(dialog).toContain("位同名候选为同一自然人");
    expect(dialog).toContain("位同名候选为不同自然人");
    // 候选行按序号 + 已有事实字段（公司 / 任职起始 / 官方 ID）展示
    expect(dialog).toContain("候选 {{ i + 1 }}");
    expect(dialog).toContain("m.companyName");
    expect(dialog).toContain("m.appointmentDate");
    expect(dialog).toContain("m.emManagerId");
  });

  it("挂进经理报告页页头 action，且不新增导航路由", () => {
    expect(report).toContain("<ManagerIdentityDecisionDialog />");
    expect(report).toContain("#action");
    expect(report).toContain(
      'import ManagerIdentityDecisionDialog from "./components/ManagerIdentityDecisionDialog.vue"'
    );
  });
});
