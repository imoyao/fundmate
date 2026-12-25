/**
 * 研究档案素材卡的断链预期态视图模型（#4084，设计稿 §9.11.3）。
 *
 * 记录是主体，原件只是附件：撤销 BYO 授权或删库后，标题、AI 摘要、我的备注
 * 与关联判断全部保留，只有原件位显示由后端实时派生的「原件不可见，重新授权后可恢复」。
 * 快照行不带任何存储状态字段，也不在前端恢复/拼接出「记录已删除」语义。
 */
export interface ResearchMaterialView {
  title: string;
  aiSummary: string;
  note: string;
  originalStatus: "available" | "unavailable";
  /** 由后端 storage_backend + 当前授权态实时派生，前端不自行推断 */
  originalHint?: string | null;
  downloadUrl?: string | null;
  visibilityHint?: string | null;
}

export interface ResearchJudgmentView {
  title: string;
  occurredAt?: string | null;
  direction?: string;
}

export interface ResearchMaterialCardView {
  title: string;
  aiSummary: string;
  note: string;
  judgments: ResearchJudgmentView[];
  showOriginalPlaceholder: boolean;
  originalPlaceholderText: string;
  downloadUrl: string | null;
  visibilityHint: string | null;
}

export const BROKEN_ORIGINAL_HINT = "原件不可见，重新授权后可恢复";

export function buildMaterialCardView(
  material: ResearchMaterialView,
  judgments: ResearchJudgmentView[] = []
): ResearchMaterialCardView {
  const unavailable = material.originalStatus === "unavailable";
  return {
    title: material.title,
    aiSummary: material.aiSummary,
    note: material.note,
    judgments: judgments.map(j => ({
      title: j.title,
      occurredAt: j.occurredAt ?? null,
      direction: j.direction ?? ""
    })),
    showOriginalPlaceholder: unavailable,
    originalPlaceholderText: unavailable
      ? material.originalHint || BROKEN_ORIGINAL_HINT
      : "",
    downloadUrl: unavailable ? null : (material.downloadUrl ?? null),
    visibilityHint: unavailable ? null : (material.visibilityHint ?? null)
  };
}
