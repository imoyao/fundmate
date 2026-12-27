<!--
  CompareDock · 底部悬浮对比栏（#1969 / design §10.1）。

  仅当「当前品类桶」≥1 时出现；显示带分类色点的 chips（优先展示篮子里的名称，
  缺失回退 symbol）+「开始对比（N）」+「清空」+「收起」。
  N=1 时按钮写「再选 1 个」并禁用；达上限时提示先移除。

  **默认收起**（owner 拍板）：加入对比后只显示一枚「对比篮（N）」胶囊，
  不摊开、不倒计时、不自动销毁——系统只呈现状态并把「要不要看 / 要比 / 要清」
  全交给用户，避免定时自动收起「自作主张」把正在操作的东西收走。
  胶囊入场 300ms ease-out 淡入；展开 / 收起用 250ms ease-in-out 过渡，
  让「收起」这个动作本身可见（design.md Motion）。收起态只存本机 localStorage
  （纯 UI 状态，不写云端偏好），显式展开写 "0"、收起写 "1"。
  色点取 --cat-01..08 令牌，与对比页槽位 / 走势图同一序列。
-->
<template>
  <Transition name="compare-dock-fold" mode="out-in">
    <button
      v-if="symbols.length && collapsed"
      key="pill"
      type="button"
      class="compare-dock__pill"
      :aria-label="`展开对比栏（${symbols.length}）`"
      :aria-expanded="false"
      @click="setCollapsed(false)"
    >
      <IconifyIconOffline icon="ep:fold" class="compare-dock__pill-icon" />
      <span>对比篮（{{ symbols.length }}）</span>
      <span class="compare-dock__pill-dots" aria-hidden="true">
        <i
          v-for="(symbol, index) in symbols.slice(0, 3)"
          :key="symbol"
          class="compare-dock__dot"
          :style="{ backgroundColor: `var(${dotToken(index)})` }"
        />
      </span>
    </button>
    <div
      v-else-if="symbols.length"
      key="expanded"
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
          title="收起到对比篮"
          @click="setCollapsed(true)"
        >
          <IconifyIconOffline icon="ep:fold" />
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
  </Transition>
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

/** 默认收起：仅显式展开过（"0"）才展开，其余一律收起 */
function readCollapsed(): boolean {
  try {
    return window.localStorage.getItem(COLLAPSED_KEY) !== "0";
  } catch {
    // 无痕 / 禁用存储：退回默认收起态，不阻断浮栏
    return true;
  }
}

const collapsed = ref(readCollapsed());

function setCollapsed(next: boolean) {
  collapsed.value = next;
  try {
    window.localStorage.setItem(COLLAPSED_KEY, next ? "1" : "0");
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

/* 胶囊入场与展开/收起过渡：design.md Motion「卡片出现 300ms ease-out」+
   「模态开关 250ms ease-in-out」，让收起动作本身可见、页面有生命感 */
.compare-dock__pill {
  display: inline-flex;
  gap: var(--space-2);
  align-items: center;
  padding: var(--space-2) var(--space-3);
  font-size: var(--text-label);
  font-weight: 500;
  color: var(--text-primary);
  cursor: pointer;
  border-radius: var(--radius-pill);
  transition:
    transform 250ms ease-in-out,
    color 150ms ease,
    border-color 150ms ease;
  animation: compare-dock-appear 300ms ease-out both;
}

.compare-dock__pill:hover {
  color: var(--brand-700);
  border-color: var(--brand-400);
  transform: translateY(-2px);
}

.compare-dock-fold-enter-active,
.compare-dock-fold-leave-active {
  transition:
    opacity 250ms ease-in-out,
    transform 250ms ease-in-out;
}

.compare-dock-fold-enter-from,
.compare-dock-fold-leave-to {
  opacity: 0;
  transform: translateY(10px) scale(0.97);
}

@keyframes compare-dock-appear {
  from {
    opacity: 0;
    transform: translateY(10px) scale(0.97);
  }

  to {
    opacity: 1;
    transform: translateY(0) scale(1);
  }
}

.compare-dock__pill-icon,
.compare-dock__collapse :deep(svg) {
  transition: transform 250ms ease-in-out;
}

.compare-dock__pill:hover .compare-dock__pill-icon,
.compare-dock__collapse:hover :deep(svg) {
  transform: translateY(2px);
}

.compare-dock__pill-dots {
  display: inline-flex;
  gap: 3px;
  align-items: center;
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

.compare-dock__collapse {
  display: inline-flex;
  gap: 2px;
  align-items: center;
}

/* 尊重系统减弱动效设置（design.md Motion） */
@media (prefers-reduced-motion: reduce) {
  .compare-dock__pill,
  .compare-dock-fold-enter-active,
  .compare-dock-fold-leave-active,
  .compare-dock__pill-icon,
  .compare-dock__collapse :deep(svg) {
    transition: none;
    animation: none;
  }
}
</style>
