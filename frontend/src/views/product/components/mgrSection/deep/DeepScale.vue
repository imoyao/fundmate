<script setup lang="ts">
import { computed } from "vue";
import BasisTip from "@/components/BasisTip/index.vue";
import type { ManagerScaleBlock } from "@/api/products";

/** 指标卡口径走标签 ⓘ，不在卡片下方铺常驻脚注 */
const BASIS_ASSETS = "季报期末净资产（亿元），与『当前估算』口径不同，不混用";
const BASIS_PERCENTILE = "同市值档池内位置；池不足 20 只或档位未判定时不出分位";
const BASIS_REDEEM = "分母为窗口期初份额，负数代表净申购";

/**
 * 季报规模与申赎（P1）：给结论带里「规模未过载 / 无赎回负反馈」两条提供原始口径。
 *
 * 三个诚实约束：
 * 1. 期末净资产是**季报**口径，与 `funds.scale` 的「当前快照估算」不同，不混用；
 * 2. 分位依赖同市值档池，池子不够或档位没判出来时显示原因，**不显示一个假分位**；
 * 3. 净赎回分母是期初份额，负数代表净流入（显示「净申购」而非「净赎回 -x%」）。
 */
const props = defineProps<{ block: ManagerScaleBlock | null }>();

const pct = computed(() => props.block?.scale_percentile);
const redeem = computed(() => props.block?.redeem);

const redeemText = computed(() => {
  const r = redeem.value;
  if (!r?.available || r.ratio == null) return r?.reason || "暂无数据";
  const abs = Math.abs(r.ratio).toFixed(1);
  return r.ratio < 0
    ? `净申购 ${abs}%（近 ${r.quarters} 季）`
    : `净赎回 ${abs}%（近 ${r.quarters} 季）`;
});
</script>

<template>
  <section class="dscale">
    <h4 class="dscale__title">规模与申赎</h4>
    <p v-if="!block?.available" class="dscale__reason">
      {{ block?.reason || "暂无季报规模与份额数据" }}
    </p>
    <template v-else>
      <div class="dscale__grid">
        <div class="dscale__item">
          <span class="dscale__label">
            期末净资产
            <BasisTip :text="BASIS_ASSETS" aria-label="期末净资产口径说明" />
          </span>
          <span class="dscale__value">
            {{
              block.net_assets == null
                ? "—"
                : `${block.net_assets.toFixed(2)} 亿`
            }}
          </span>
          <span class="dscale__meta"
            >{{ block.net_assets_period || "" }} · 季报口径</span
          >
        </div>
        <div class="dscale__item">
          <span class="dscale__label">
            同档规模分位
            <BasisTip
              :text="BASIS_PERCENTILE"
              aria-label="同档规模分位口径说明"
            />
          </span>
          <span class="dscale__value">
            {{
              pct?.available && pct.percentile != null
                ? `P${pct.percentile.toFixed(0)}`
                : "—"
            }}
          </span>
          <span class="dscale__meta">
            {{
              pct?.available
                ? `池 ${pct.pool_size} 只`
                : pct?.reason || "不可用"
            }}
          </span>
        </div>
        <div class="dscale__item">
          <span class="dscale__label">
            份额变动
            <BasisTip :text="BASIS_REDEEM" aria-label="份额变人口径说明" />
          </span>
          <span class="dscale__value">{{ redeemText }}</span>
          <span class="dscale__meta">分母为窗口期初份额</span>
        </div>
      </div>
    </template>
  </section>
</template>

<style lang="scss" scoped>
@use "../mgr-base";
@use "@/style/breakpoints" as bp;

.dscale {
  margin-top: var(--space-5);
}

.dscale__title {
  margin: 0 0 var(--space-2);
  font-size: var(--text-label);
  color: var(--text-primary);
}

.dscale__reason {
  margin: 0;
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.dscale__grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--space-2);
}

.dscale__item {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: var(--space-3);
  background: var(--bg-subtle, var(--bg-card));
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
}

.dscale__label,
.dscale__meta {
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.dscale__label {
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
}

.dscale__meta {
  color: var(--text-tertiary-ink);
}

.dscale__value {
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

@include bp.below("sm") {
  .dscale__grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
