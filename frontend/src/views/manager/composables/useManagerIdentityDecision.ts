// #4214 第 3 层：同名身份候选的轻量裁决入口（只处理官方 ID 收敛后仍存疑的少数候选）。
//
// 为什么是「报告页页头的一个按钮 + 弹窗」而不是独立后台页：
// - 后端 `/api/products/manager-career/candidates|confirm|reject/` 与前端 API 封装已齐，
//   缺的只是消费入口；绝大多数同名已由官方 em_manager_id 确定性归并（123 → 1），
//   不值得为一组待裁决候选新增路由、侧边栏项和整套筛选页。
// - 证据只做展示，评分仅用于排序，**绝不自动合并**；confirm/reject 均走 append-only 审计。
// - 无 pending 组时不渲染按钮，不给报告页增加视觉噪音。

import { onMounted, ref } from "vue";
import {
  confirmManagerCareerLink,
  getManagerCareerCandidates,
  rejectManagerCareerLink,
  type IdentityCandidateGroup
} from "@/api/products/managerCareer";

export interface IdentityEvidenceManager {
  mgrCode: string;
  companyName: string | null;
  appointmentDate: string | null;
  emManagerId: string | null;
}

export interface IdentityEvidenceView {
  sameCompany: boolean;
  sharedFunds: string[];
  overlapping: boolean;
  conflictSignal: boolean;
  managers: IdentityEvidenceManager[];
}

const asArray = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);
const asString = (v: unknown): string | null =>
  typeof v === "string" && v.trim() ? v : null;
const asBool = (v: unknown): boolean => v === true;

/** 后端 evidence JSON → 展示模型；缺字段一律空/假，不猜、不估算。 */
export function evidenceViewOf(
  group: IdentityCandidateGroup
): IdentityEvidenceView {
  const raw = (group.evidence ?? {}) as Record<string, unknown>;
  const managers = asArray(raw.managers)
    .map(item => {
      const m = (item ?? {}) as Record<string, unknown>;
      return {
        mgrCode: asString(m.mgr_code) ?? "—",
        companyName: asString(m.company_name),
        appointmentDate: asString(m.appointment_date),
        emManagerId: asString(m.em_manager_id)
      };
    })
    .filter(m => m.mgrCode !== "—");
  return {
    sameCompany: asBool(raw.same_company),
    sharedFunds: asArray(raw.shared_funds)
      .map(v => asString(v))
      .filter((v): v is string => v != null),
    overlapping: asBool(raw.overlapping),
    conflictSignal: asBool(raw.conflict_signal),
    managers
  };
}

export function useManagerIdentityDecision() {
  const groups = ref<IdentityCandidateGroup[]>([]);
  const loading = ref(false);
  const savingId = ref<number | null>(null);
  const error = ref<string | null>(null);

  async function load() {
    loading.value = true;
    error.value = null;
    try {
      const res = await getManagerCareerCandidates(undefined, "pending");
      groups.value = res.data ?? [];
    } catch {
      groups.value = [];
      error.value = "待裁决候选读取失败，稍后刷新重试。";
    } finally {
      loading.value = false;
    }
  }

  async function decide(
    action: "confirm" | "reject",
    group: IdentityCandidateGroup,
    note?: string
  ): Promise<boolean> {
    savingId.value = group.id;
    error.value = null;
    try {
      const call =
        action === "confirm"
          ? confirmManagerCareerLink
          : rejectManagerCareerLink;
      await call({
        candidate_id: group.id,
        note: note?.trim() || undefined
      });
      groups.value = groups.value.filter(g => g.id !== group.id);
      return true;
    } catch {
      error.value =
        action === "confirm"
          ? "确认失败，未改动身份归并。"
          : "否决失败，未改动身份归并。";
      return false;
    } finally {
      savingId.value = null;
    }
  }

  onMounted(load);
  return { groups, loading, savingId, error, load, decide };
}
