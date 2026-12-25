<script setup lang="ts">
import { computed } from "vue";
import BasisTip from "@/components/BasisTip/index.vue";
import type { ManagerScaleBlock } from "@/api/products";
import { plainBasisText, scaleFlowCard } from "../deepModel";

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
const flow = computed(() => scaleFlowCard(props.block?.redeem));

const basisTip = computed(
  () =>
    plainBasisText(props.block?.basis) ||
    "规模取季报期末净资产；分位为同市值档基金池内的位置；净赎回以期初份额为分母。"
);
</script>

<template>
  <section class="dscale">
    <div class="dscale__head">
      <h4 class="dscale__title">规模与申赎</h4>
      <BasisTip :text="basisTip" aria-label="规模与申赎口径说明" />
    </div>
    <p v-if="!block?.available" class="dscale__reason">
      {{ block?.reason || "暂无季报规模与份额数据" }}
    </p>
    <template v-else>
      <div class="dscale__grid">
        <div class="dscale__item">
          <span class="dscale__label">期末净资产</span>
          <span class="dscale__value">
            {{ block.net_assets == null ? "—" : block.net_assets.toFixed(2) }}
            <span v-if="block.net_assets != null" class="dscale__unit">亿</span>
          </span>
          <span class="dscale__meta"
            >{{ block.net_assets_period || "" }} · 季报口径</span
          >
        </div>
        <div class="dscale__item">
          <span class="dscale__label">同档规模分位</span>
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
                ? `同类池 ${pct.pool_size} 只`
                : pct?.reason || "不可用"
            }}
          </span>
        </div>
        <div class="dscale__item">
          <span class="dscale__label">{{ flow.title }}</span>
          <span class="dscale__value">
            {{ flow.value
            }}<span v-if="flow.unit" class="dscale__unit">{{ flow.unit }}</span>
          </span>
          <span class="dscale__meta">{{ flow.caption }}</span>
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

.dscale__head {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  margin-bottom: var(--space-2);
}

.dscale__title {
  margin: 0;
  font-size: var(--text-label);
  font-weight: 600;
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

.dscale__meta {
  color: var(--text-tertiary-ink);
}

.dscale__value {
  font-size: var(--text-heading);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  line-height: 1.2;
  color: var(--text-primary);
}

.dscale__unit {
  margin-left: 2px;
  font-size: var(--text-small);
  font-weight: 400;
  color: var(--text-tertiary-ink);
}

@include bp.below("sm") {
  .dscale__grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
