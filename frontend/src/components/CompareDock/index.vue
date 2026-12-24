<!--
  CompareDock · 底部悬浮对比栏（#1969）。

  仅当「当前品类桶」≥1 时出现；显示带曲线色点的 chips +「开始对比（N）」+「清空」。
  N=1 时按钮写「再选 1 个」并禁用；达上限时「+ 添加」置灰并提示先移除。
  色点取 --chart-01..08 令牌，与对比页槽位 / 走势图同一序列。
-->
<template>
  <div
    v-if="symbols.length"
    class="compare-dock"
    role="region"
    aria-label="对比栏"
  >
    <span class="compare-dock__label">
      {{ COMPARE_KIND_LABELS[kind] }}对比
    </span>
    <div class="compare-dock__chips">
      <span
        v-for="(symbol, index) in symbols"
        :key="symbol"
        class="compare-dock__chip"
      >
        <i
          class="compare-dock__dot"
          :style="{ backgroundColor: `var(${dotToken(index)})` }"
        />
        <span class="compare-dock__symbol">{{ symbol }}</span>
        <button
          type="button"
          class="compare-dock__remove"
          :aria-label="`移出 ${symbol}`"
          @click="basket.remove(kind, symbol)"
        >
          <IconifyIconOffline icon="ep:close" />
        </button>
      </span>
      <span v-if="symbols.length < limit" class="compare-dock__more">
        还可加 {{ limit - symbols.length }} 个
      </span>
      <span v-else class="compare-dock__more">已达上限</span>
    </div>
    <div class="compare-dock__acts">
      <el-button size="small" text @click="basket.clear(kind)">清空</el-button>
      <el-button
        type="primary"
        size="small"
        :disabled="symbols.length < COMPARE_MIN"
        @click="openCompare"
      >
        {{
          symbols.length < COMPARE_MIN
            ? "再选 1 个"
            : `开始对比（${symbols.length}）`
        }}
      </el-button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted } from "vue";
import { useRouter } from "vue-router";
import { Icon as IconifyIconOffline } from "@iconify/vue";
import {
  useCompareBasket,
  COMPARE_DOT_TOKENS,
  COMPARE_LIMITS,
  COMPARE_MIN,
  COMPARE_KIND_LABELS,
  type CompareKind
} from "@/composables/compareBasket";

defineOptions({ name: "CompareDock" });

const props = defineProps<{
  kind: CompareKind;
}>();

const router = useRouter();
const basket = useCompareBasket();
const symbols = computed(() => basket.symbolsOf(props.kind));
const limit = computed(() => COMPARE_LIMITS[props.kind]);

onMounted(() => void basket.load());

function dotToken(index: number) {
  return COMPARE_DOT_TOKENS[index % COMPARE_DOT_TOKENS.length];
}

function openCompare() {
  if (symbols.value.length < COMPARE_MIN) return;
  void router.push({
    name: "ProductCompare",
    params: { assetType: props.kind },
    query: { symbols: symbols.value.join(",") }
  });
}
</script>

<style scoped>
/* 交互元素键盘焦点：design.md 双环 --focus-ring */
.compare-slot__remove:focus-visible,
.compare-slot--add:focus-visible,
.compare-dock__remove:focus-visible,
.compare-toggle:focus-visible {
  outline: none;
  box-shadow: var(--focus-ring);
}

.compare-dock {
  position: fixed;
  right: var(--space-standard);
  bottom: var(--space-standard);
  z-index: 20;
  display: flex;
  gap: var(--space-compact);
  align-items: center;
  max-width: calc(100% - var(--space-loose));
  padding: var(--space-2) var(--space-3);

  /* 避让右下角「记一笔」FAB（design.md · 三条硬约定） */
  margin-right: var(--layout-fab-safe, 0);
  background-color: var(--glass-bg);
  border: 1px solid var(--glass-border);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-float);
  backdrop-filter: blur(12px) saturate(160%);
}

.compare-dock__label {
  flex: none;
  font-size: var(--text-label);
  font-weight: 500;
  color: var(--text-primary);
}

.compare-dock__chips {
  display: flex;
  gap: var(--space-1);
  align-items: center;
  min-width: 0;
  overflow-x: auto;
}

.compare-dock__chip {
  display: inline-flex;
  flex: none;
  gap: var(--space-1);
  align-items: center;
  padding: 2px var(--space-2);
  font-size: var(--text-label);
  color: var(--text-secondary);
  background-color: var(--bg-card);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-pill);
}

.compare-dock__dot {
  flex: none;
  width: 8px;
  height: 8px;
  border-radius: 50%;
}

.compare-dock__symbol {
  font-variant-numeric: tabular-nums;
}

.compare-dock__remove {
  display: inline-flex;
  align-items: center;
  padding: 0;
  color: var(--text-tertiary-ink);
  cursor: pointer;
  background: none;
  border: none;
  transition: color 150ms ease;
}

.compare-dock__remove:hover {
  color: var(--brand-700);
}

.compare-dock__more {
  flex: none;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.compare-dock__acts {
  display: flex;
  flex: none;
  gap: var(--space-1);
  align-items: center;
}
</style>
