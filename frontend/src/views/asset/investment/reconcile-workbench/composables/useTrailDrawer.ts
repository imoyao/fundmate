/**
 * 份额/分红面板「去核对」的就地流水抽屉状态（2026-12-21 评审稿 §3.2）。
 *
 * 从 index.vue 抽出：页面 .vue 有 400 行守卫，抽屉状态 + 刷新判据属于
 * 可独立测试的逻辑，放 composable 里既压回行数，也让"改完走哪条刷新路径"
 * 有单一出处（不在页面里散着）。
 */
import { computed, ref } from "vue";
import type {
  DividendEvidenceItem,
  ShareIntegrityItem
} from "@/api/reconciliation";

export interface TrailTarget {
  symbol: string;
  ledgerId: number | null;
  productName: string;
  assetType: string | null;
}

/** reload 由调用方注入，避免本 composable 依赖整个 domains 组合根 */
export function useTrailDrawer(
  reload: (key: string) => Promise<void>,
  /** 写操作闸门（#3963）：抽屉里能改 / 删流水，快照态不该打开 */
  guardWrite?: () => boolean
) {
  const trailTarget = ref<TrailTarget | null>(null);
  const trailVisible = computed({
    get: () => trailTarget.value !== null,
    set: open => {
      if (!open) trailTarget.value = null;
    }
  });

  function openTrailDrawer(
    item: ShareIntegrityItem | DividendEvidenceItem
  ): void {
    if (guardWrite?.()) return;
    trailTarget.value = {
      symbol: item.symbol,
      ledgerId: item.ledger_id,
      productName: item.name,
      assetType: "asset_type" in item ? item.asset_type : null
    };
  }

  /** 流水改完走 reload("trail")：先跑域 B 对账再重拉各域，不能只重拉清单 */
  function onTrailChanged(): void {
    void reload("trail");
  }

  return { trailTarget, trailVisible, openTrailDrawer, onTrailChanged };
}
