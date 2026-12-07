<!--
  CashFlowPlaceholder · 资金流动的「加载中 / 真·空」两态（2026-12-07）

  ## 为什么需要它

  面板原先没有 loading 态：数据回来之前 `totals` 是 null，`money(null)` 渲染成
  「—」，两张图拿到空数组就画出一块空白画布——**首屏那 0.3~1 秒与「这个账户
  没有资金流动数据」长得一模一样**。实测截图（1440，账户 id=12）就是四格全 `—`
  ＋两块空图＋一行图例，而接口其实返回了 366 个净值点。

  现在：加载中给结构匹配的占位（不是「—」，也不是空图）；真的没数据才说
  「暂无」——两种状态必须能区分，否则用户会把「还没到」读成「没有」。

  拆成独立文件的另一个理由：`index.vue` 已 384 行，页面规模门禁阈值 400，
  两态样式内联会直接顶破。
-->
<template>
  <div v-if="kind === 'loading'" class="cash-flow-skeleton" aria-busy="true">
    <span class="cash-flow-skeleton__sr">资金流动数据加载中</span>
    <div class="cash-flow-skeleton__metrics" aria-hidden="true">
      <div v-for="i in 4" :key="i" class="cash-flow-skeleton__metric">
        <div class="cash-flow-skeleton__bar cash-flow-skeleton__bar--label" />
        <div class="cash-flow-skeleton__bar cash-flow-skeleton__bar--value" />
      </div>
    </div>
    <div class="cash-flow-skeleton__chart" aria-hidden="true" />
  </div>

  <p v-else class="cash-flow-empty">
    {{ text }}
  </p>
</template>

<script setup lang="ts">
defineOptions({ name: "CashFlowPlaceholder" });

withDefaults(
  defineProps<{
    /** loading = 取数中；empty = 拿到了，但确实没有可画的数据 */
    kind: "loading" | "empty";
    text?: string;
  }>(),
  { text: "" }
);
</script>

<style scoped>
.cash-flow-skeleton {
  display: flex;
  flex-direction: column;
  gap: var(--space-standard);
  margin-top: var(--space-standard);
}

.cash-flow-skeleton__sr {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  white-space: nowrap;
  clip-path: inset(50%);
}

.cash-flow-skeleton__metrics {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}

.cash-flow-skeleton__metric {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.cash-flow-skeleton__bar,
.cash-flow-skeleton__chart {
  background-color: var(--bg-subtle);
  border-radius: var(--radius-sm, 4px);
}

.cash-flow-skeleton__bar--label {
  width: 48px;
  height: 12px;
}

.cash-flow-skeleton__bar--value {
  width: 96px;
  height: 20px;
}

/* 与真实净值图同高（.chart--line 280px），骨架消失时不产生高度跳变 */
.cash-flow-skeleton__chart {
  height: 280px;
}

.cash-flow-empty {
  margin: var(--space-standard) 0 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

@media (width <= 640px) /* breakpoint-allow: 卡片内四宫格换行（内容级） */ {
  .cash-flow-skeleton__metrics {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
