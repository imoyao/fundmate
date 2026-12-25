<!--
  对比页右侧锚点导航（design §10.5）。

  对比页较长（走势 + 6+ 个指标块），右侧细轨道帮助直接跳到目标块并随滚动高亮。
  取舍：
  - 用 scroll 事件 + 距顶最近判定，不引入 IntersectionObserver 多观察器复杂度；
    条目数量个位数、滚动处理只读 offsetTop，成本可忽略（rAF 合帧）。
  - 窄屏（< lg）隐藏：手机上轨道会盖住内容，且页面本身以纵向滑动为主。
  - 锚点仍是 <a href="#id">：无 JS 时也能跳转；点击时 preventDefault 走平滑滚动。
-->
<template>
  <nav v-if="items.length > 1" class="compare-toc" aria-label="对比页导航">
    <a
      v-for="item in items"
      :key="item.id"
      :href="`#${item.id}`"
      class="compare-toc__item"
      :class="{ 'is-active': activeId === item.id }"
      :aria-current="activeId === item.id ? 'true' : undefined"
      @click.prevent="go(item.id)"
    >
      {{ item.label }}
    </a>
  </nav>
</template>

<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import type { CompareTocItem } from "../compareModel";

defineOptions({ name: "CompareToc" });

const props = defineProps<{
  items: CompareTocItem[];
}>();

const emit = defineEmits<{
  (e: "update:active", id: string): void;
}>();

const activeId = ref("");
let frame = 0;

function updateActive() {
  if (!props.items.length) return;
  // 取「顶部已越过锚点线（96px，给页头留位）」的最后一个块
  let current = props.items[0].id;
  for (const item of props.items) {
    const el = document.getElementById(item.id);
    if (!el) continue;
    if (el.getBoundingClientRect().top <= 96) current = item.id;
  }
  activeId.value = current;
}

function onScroll() {
  if (frame) return;
  frame = window.requestAnimationFrame(() => {
    frame = 0;
    updateActive();
  });
}

function go(id: string) {
  const el = document.getElementById(id);
  if (!el) return;
  el.scrollIntoView({ behavior: "smooth", block: "start" });
  activeId.value = id;
}

onMounted(() => {
  window.addEventListener("scroll", onScroll, { passive: true });
  void nextTick(updateActive);
});

onBeforeUnmount(() => {
  window.removeEventListener("scroll", onScroll);
  if (frame) window.cancelAnimationFrame(frame);
});

watch(
  () => props.items,
  () => void nextTick(updateActive),
  { deep: true }
);

// 页级吸顶条要用「当前块标题」：TOC 已在算当前块，避免第二套滚动监听。
watch(activeId, id => emit("update:active", id));
</script>

<style scoped lang="scss">
@use "@/style/breakpoints" as bp;

.compare-toc {
  position: fixed;
  top: 50%;
  right: var(--space-3);
  z-index: 10;
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  max-height: 60vh;
  padding: var(--space-2) var(--space-1);
  overflow-y: auto;
  border-left: 1px solid var(--border-light);
  transform: translateY(-50%);

  @include bp.below("lg") {
    display: none;
  }
}

.compare-toc__item {
  padding: 2px var(--space-2);
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
  white-space: nowrap;
  text-decoration: none;
  border-left: 2px solid transparent;
  transition:
    color 150ms ease,
    border-color 150ms ease;
}

.compare-toc__item:hover {
  color: var(--text-secondary);
}

.compare-toc__item.is-active {
  color: var(--brand-700);
  border-left-color: var(--brand-700);
}

.compare-toc__item:focus-visible {
  outline: none;
  box-shadow: var(--focus-ring);
}
</style>
