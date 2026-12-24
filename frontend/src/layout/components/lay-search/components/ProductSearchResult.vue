<script setup lang="ts">
import { useResizeObserver } from "@pureadmin/utils";
import { useEpThemeStoreHook } from "@/store/modules/epTheme";
import { ref, computed, getCurrentInstance, onMounted } from "vue";
import EnterOutlined from "@/assets/svg/enter_outlined.svg?component";
import type { ProductSearchRow } from "../productSearchModel";

interface Props {
  options: ProductSearchRow[];
  value: string;
  /** 是否可进入详情（当前品类暂无详情页时禁用回车与点击） */
  navigable?: boolean;
}

interface Emits {
  (e: "update:value", val: string): void;
  (e: "enter"): void;
}

const resultRef = ref();
const innerHeight = ref();
const emit = defineEmits<Emits>();
const instance = getCurrentInstance()!;
const props = withDefaults(defineProps<Props>(), { navigable: true });

const itemStyle = computed(() => {
  return (item: ProductSearchRow) =>
    item.key === active.value
      ? {
          background: useEpThemeStoreHook().epThemeColor,
          color: "var(--text-inverse)"
        }
      : {};
});

const active = computed({
  get() {
    return props.value;
  },
  set(val: string) {
    emit("update:value", val);
  }
});

function handleMouse(item: ProductSearchRow) {
  active.value = item.key;
}

function handleTo(item: ProductSearchRow) {
  if (!props.navigable) return;
  active.value = item.key;
  emit("enter");
}

function resizeResult() {
  innerHeight.value = window.innerHeight - window.innerHeight / 10 - 140;
}

useResizeObserver(resultRef, resizeResult);

function handleScroll(index: number) {
  const curInstance = instance?.proxy?.$refs[`productItemRef${index}`];
  if (!curInstance) return 0;
  const curRef = (
    Array.isArray(curInstance) ? curInstance[0] : curInstance
  ) as ElRef;
  const scrollTop = curRef.offsetTop + 128;
  return scrollTop > innerHeight.value ? scrollTop - innerHeight.value : 0;
}

onMounted(() => {
  resizeResult();
});

defineExpose({ handleScroll });
</script>

<template>
  <div ref="resultRef" class="product-result">
    <div
      v-for="(item, index) in options"
      :key="item.key"
      :ref="'productItemRef' + index"
      class="product-result-item dark:bg-[#1d1d1d]"
      :style="itemStyle(item)"
      role="button"
      tabindex="0"
      :aria-disabled="!navigable"
      @keydown.enter="handleTo(item)"
      @click="handleTo(item)"
      @mouseenter="handleMouse(item)"
      @focus="handleMouse(item)"
    >
      <span class="product-result-name">{{ item.name }}</span>
      <span v-if="item.sub" class="product-result-sub">{{ item.sub }}</span>
      <span class="product-result-type">{{ item.type }}</span>
      <EnterOutlined v-if="navigable" />
    </div>
  </div>
</template>

<style lang="scss" scoped>
.product-result {
  padding-bottom: 12px;

  &-item {
    display: flex;
    align-items: center;
    height: 56px;
    padding: 14px;
    margin-top: 8px;
    cursor: pointer;
    border: 0.1px solid var(--border-default);
    border-radius: 4px;
    transition: font-size 0.16s;
  }

  &-name {
    flex: 1;
    overflow: hidden;
    text-overflow: ellipsis;
    font-weight: 500;
    white-space: nowrap;
  }

  &-sub {
    margin-left: 8px;
    font-size: var(--text-label);
    color: var(--text-secondary);
    white-space: nowrap;
  }

  &-type {
    margin-left: 8px;
    font-size: var(--text-label);
    color: var(--text-secondary);
    white-space: nowrap;
  }
}
</style>
