<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";

/**
 * 长标题溢出时滚动展示（#1968）。
 *
 * 只在实测 `scrollWidth > clientWidth` 时启用，短标题零动效；滚动幅度按实际溢出距离
 * 计算，hover / 键盘焦点暂停以便阅读，`prefers-reduced-motion` 下退回换行展示。
 */
const props = defineProps<{
  text: string;
}>();

const root = ref<HTMLElement>();
const overflowing = ref(false);
const distance = ref(0);
const duration = ref(6);

function measure() {
  const el = root.value;
  if (!el) return;
  const over = el.scrollWidth - el.clientWidth;
  // 1px 容差：亚像素取整不应触发滚动
  if (over > 1) {
    overflowing.value = true;
    distance.value = Math.round(over);
    duration.value = Math.max(6, Math.round(over / 36));
  } else {
    overflowing.value = false;
    distance.value = 0;
  }
}

let observer: ResizeObserver | null = null;

onMounted(() => {
  void nextTick(measure);
  if (typeof ResizeObserver !== "undefined" && root.value) {
    observer = new ResizeObserver(() => measure());
    observer.observe(root.value);
  }
  window.addEventListener("resize", measure);
});

onBeforeUnmount(() => {
  observer?.disconnect();
  window.removeEventListener("resize", measure);
});

watch(
  () => props.text,
  () => void nextTick(measure)
);
</script>

<template>
  <h1
    ref="root"
    class="overflow-title"
    :class="{ 'is-overflowing': overflowing }"
    :tabindex="overflowing ? 0 : undefined"
    :style="{
      '--overflow-distance': `${distance}px`,
      '--scroll-duration': `${duration}s`
    }"
  >
    <span class="overflow-title__text">{{ text }}</span>
  </h1>
</template>

<style scoped>
.overflow-title {
  max-width: 100%;
  overflow: hidden;
  white-space: nowrap;
}

.overflow-title:focus-visible {
  outline: none;
  border-radius: var(--radius-sm);
  box-shadow: var(--focus-ring);
}

.overflow-title__text {
  display: inline-block;
  vertical-align: top;
}

.overflow-title.is-overflowing .overflow-title__text {
  animation: overflow-title-scroll var(--scroll-duration, 6s) linear infinite;
  will-change: transform;
}

.overflow-title.is-overflowing:hover .overflow-title__text,
.overflow-title.is-overflowing:focus .overflow-title__text {
  animation-play-state: paused;
}

@keyframes overflow-title-scroll {
  0%,
  12% {
    transform: translateX(0);
  }

  44%,
  56% {
    transform: translateX(calc(var(--overflow-distance, 0px) * -1));
  }

  88%,
  100% {
    transform: translateX(0);
  }
}

@media (prefers-reduced-motion: reduce) {
  .overflow-title {
    overflow: visible;
    white-space: normal;
  }

  .overflow-title.is-overflowing .overflow-title__text {
    display: inline;
    transform: none;
    animation: none;
  }
}
</style>
