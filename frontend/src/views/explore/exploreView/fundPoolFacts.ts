// frontend/src/views/explore/exploreView/fundPoolFacts.ts
// P6-3 #4196 探索/热度榜证据完备度纯函数（不依赖 http，便于契约测试）。
import type { FundPoolRow } from "@/api/fundPool";

export function completenessOf(row: FundPoolRow): {
  text: string;
  title: string;
} {
  const c = row.evidence_completeness;
  if (!c) return { text: "—", title: "本地无定期报告扩展指标" };
  return {
    text: `${c.covered} / ${c.total}`,
    title: c.missing.length
      ? `未披露：${c.missing.join(" / ")}；${c.basis}`
      : c.basis
  };
}
