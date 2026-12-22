/**
 * 处理区（`ReconQueueDetail.vue`）的只读派生判据，2026-12-22 从组件下沉。
 *
 * 组件要守 `check_vue_size.mjs` 的 400 行门禁；纯派生离开 Vue 上下文后
 * 既能减行，也能被 vitest 直接覆盖（与 `reconDrawer.ts` 同一处置）。
 */
import type { DanglingRefList } from "@/api/reconciliation";
import { bucketByStage } from "./danglingRefEnrichScope";

/** 域 F 的阶段桶（漏斗判据）。组件只读，不在这里再判一次「哪个阶段该合并」。 */
export function stageBucketsOf(dangling: DanglingRefList | null) {
  return bucketByStage(dangling?.groups ?? []);
}
