<script setup lang="ts">
/**
 * 「经理透视」单栏加载骨架（2026-12-23）。
 *
 * 为什么要有骨架（而不是只写一句「正在取数」）：这条链路冷启动实测约 12s，
 * 期间若只放一句文案，出图瞬间版面会从 96px 的空态**跳到几百px 的真图**——
 * 用户上一轮反馈的「位置很奇怪」就是同一类重排问题。骨架把版面先占到位。
 *
 * 骨架尺寸按**真实内容**排（不是随便几条），否则仍会跳：
 * - `htbr`：KPI 两格（同类排名 / 超越同类）→ 雷达 280px（见 ManagerScoreRadar）+ 6 行子弹条；
 * - `ttfund`：业绩概览 6 格（`auto-fit minmax(140px,1fr)` 同真实网格）+ 风险表 4 行。
 *
 * 流光**不自写渐变**：统一 `@include sk.wave-bar`（`src/style/_skeleton.scss` 单一来源，
 * 换色 / 减动效降级只改那里）。
 */
defineProps<{ variant: "htbr" | "ttfund" }>();
</script>

<template>
  <div class="mgr-skel" aria-hidden="true">
    <template v-if="variant === 'htbr'">
      <div class="mgr-skel__cells mgr-skel__cells--kpi">
        <div v-for="i in 2" :key="i" class="mgr-skel__cell">
          <span class="mgr-skel__bar mgr-skel__bar--label" />
          <span class="mgr-skel__bar mgr-skel__bar--value" />
        </div>
      </div>
      <div class="mgr-skel__radar">
        <span class="mgr-skel__chart" />
        <div class="mgr-skel__rows">
          <span
            v-for="i in 6"
            :key="i"
            class="mgr-skel__bar mgr-skel__bar--row"
          />
        </div>
      </div>
    </template>

    <template v-else>
      <div class="mgr-skel__cells mgr-skel__cells--perf">
        <div v-for="i in 6" :key="i" class="mgr-skel__cell">
          <span class="mgr-skel__bar mgr-skel__bar--label" />
          <span class="mgr-skel__bar mgr-skel__bar--value" />
        </div>
      </div>
      <div class="mgr-skel__rows mgr-skel__rows--table">
        <span
          v-for="i in 4"
          :key="i"
          class="mgr-skel__bar mgr-skel__bar--row"
        />
      </div>
    </template>
  </div>
</template>

<style lang="scss" scoped>
@use "@/style/skeleton" as sk;

.mgr-skel {
  display: grid;
  gap: var(--space-3);

  &__cells {
    display: grid;
    gap: var(--space-3);

    /* 与真实布局同网格：KPI 两格并排、业绩概览按 140px 自适应 */
    &--kpi {
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }

    &--perf {
      grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
    }
  }

  &__cell {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
  }

  &__radar {
    @container mgr-score (min-width: 720px) {
      grid-template-columns: minmax(0, 3fr) minmax(0, 2fr);
      align-items: start;
    }

    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-3);
  }

  &__chart {
    height: 280px; /* 与 ManagerScoreRadar 的 __chart 同高，出图不跳 */
    border-radius: var(--radius-md);

    @include sk.wave-bar;
  }

  &__rows {
    display: grid;
    gap: var(--space-2);
    align-content: start;

    &--table {
      gap: var(--space-3);
    }
  }

  &__bar {
    display: block;
    height: 12px;

    @include sk.wave-bar;

    &--label {
      width: 48%;
      height: 10px;
    }

    &--value {
      width: 64%;
      height: 18px;
    }
  }
}
</style>
