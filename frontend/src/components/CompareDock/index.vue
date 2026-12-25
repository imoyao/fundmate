<!--
  CompareDock · 底部悬浮对比栏（#1969 / design §10.1）。

  仅当「当前品类桶」≥1 时出现；显示带分类色点的 chips（优先展示篮子里的名称，
  缺失回退 symbol）+「开始对比（N）」+「清空」+「收起」。
  N=1 时按钮写「再选 1 个」并禁用；达上限时提示先移除。
  「收起」后缩成一枚「对比篮（N）」胶囊（点击展开）；收起态只存本机 localStorage
  （纯 UI 状态，不写云端偏好），清空 / 打开对比行为不变。
  色点取 --cat-01..08 令牌，与对比页槽位 / 走势图同一序列。
-->
<template>
  <template v-if="symbols.length">
    <button
      v-if="collapsed"
      type="button"
      class="compare-dock__pill"
      :aria-label="`展开对比栏（${symbols.length}）`"
      :aria-expanded="false"
      @click="setCollapsed(false)"
    >
      <IconifyIconOffline icon="ep:fold" />
      对比篮（{{ symbols.length }}）
    </button>
    <div v-else class="compare-dock" role="region" aria-label="对比栏">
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
            aria-hidden="true"
          />
          <span class="compare-dock__symbol">{{ nameOf(symbol) }}</span>
          <button
            type="button"
            class="compare-dock__remove"
            :aria-label="`移出 ${nameOf(symbol)}`"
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
        <el-button
          size="small"
          text
          class="compare-dock__collapse"
          @click="setCollapsed(true)"
        >
          收起
        </el-button>
        <el-button size="small" text @click="basket.clear(kind)"
          >清空</el-button
        >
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
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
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

const COLLAPSED_KEY = "compare-dock-collapsed";

const props = defineProps<{
  kind: CompareKind;
}>();

const router = useRouter();
const basket = useCompareBasket();
const symbols = computed(() => basket.symbolsOf(props.kind));
const limit = computed(() => COMPARE_LIMITS[props.kind]);

function readCollapsed(): boolean {
  try {
    return window.localStorage.getItem(COLLAPSED_KEY) === "1";
  } catch {
    // 无痕 / 禁用存储：退回展开态，不阻断浮栏
    return false;
  }
}

const collapsed = ref(readCollapsed());

function setCollapsed(next: boolean) {
  collapsed.value = next;
  try {
    if (next) window.localStorage.setItem(COLLAPSED_KEY, "1");
    else window.localStorage.removeItem(COLLAPSED_KEY);
  } catch {
    // 存不进去只影响下次是否记住，本页状态照常切换
  }
}

/** chips / aria-label 统一取篮子里的展示名（缺失回退 symbol） */
function nameOf(symbol: string) {
  return basket.nameOf(props.kind, symbol);
}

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
.compare-dock__remove:focus-visible,
.compare-dock__pill:focus-visible,
.compare-dock__collapse:focus-visible {
  outline: none;
  box-shadow: var(--focus-ring);
}

.compare-dock,
.compare-dock__pill {
  position: fixed;
  right: var(--space-standard);
  bottom: var(--space-standard);
  z-index: 20;

  /* 避让右下角「记一笔」FAB（design.md · 三条硬约定） */
  margin-right: var(--layout-fab-safe, 0);
  background-color: var(--glass-bg);
  border: 1px solid var(--glass-border);
  box-shadow: var(--shadow-float);
  backdrop-filter: blur(12px) saturate(160%);
}

.compare-dock {
  display: flex;
  gap: var(--space-compact);
  align-items: center;
  max-width: calc(100% - var(--space-loose));
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-md);
}

.compare-dock__pill {
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
  padding: var(--space-2) var(--space-3);
  font-size: var(--text-label);
  font-weight: 500;
  color: var(--text-primary);
  cursor: pointer;
  border-radius: var(--radius-pill);
}

.compare-dock__pill:hover {
  color: var(--brand-700);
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
