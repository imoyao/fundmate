<script setup lang="ts">
/**
 * 「经理透视」首访加载态（2026-12-23）：骨架占位 + 一句话说明。
 *
 * 两者分工不同，缺一都不够：
 * - 骨架负责「版面先到位」，避免出图时从空态跳到真图（用户上一轮反馈的「位置很奇怪」）；
 * - 这句话负责「为什么慢、要等多久」——12s 的纯扫光会被读成假死，实测数字写出来才对得起用户。
 *
 * 只在**一条 source 都还没有**时用它；已经拿到部分结果（例如华泰出图、天天基金还在取数）
 * 时不该整块换成骨架，那种情况由 `ManagerScore.vue` 逐栏替换。
 */
import ManagerScoreSkeleton from "./ManagerScoreSkeleton.vue";
</script>

<template>
  <div class="mgr-score-busy">
    <p class="mgr-score-busy__hint">正在向上游取数，首次加载约需 10~15 秒。</p>
    <div class="mgr-score-busy__cols">
      <div
        v-for="v in ['htbr', 'ttfund'] as const"
        :key="v"
        class="mgr-score-busy__col"
      >
        <ManagerScoreSkeleton :variant="v" />
      </div>
    </div>
  </div>
</template>

<style lang="scss" scoped>
.mgr-score-busy {
  &__hint {
    margin: 0 0 var(--space-3);
    font-size: var(--text-label);
    line-height: 1.6;
    color: var(--text-tertiary-ink);
  }

  &__cols {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-4);
  }

  &__col {
    min-width: 0;
    padding: var(--space-3) var(--space-4);
    background: var(--bg-soft);
    border-radius: var(--radius-md);
  }
}
</style>
