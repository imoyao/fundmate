<!--
  CompareToggle · 统一的「对比」入口按钮（#1969 / design §10.1）。

  与自选 toggle 同级并列，但不写自选：三态
  - 未加入：`＋ 对比`
  - 已加入：`✓ 已加入对比`
  - 当前品类桶已满：`对比已满 N 个`
  §10.1 起点击**不再移出**：未加入先加入（已满只提示、不静默丢弃），随后一律
  打开同一个 `CompareAddDialog`（已选 chips + 同品类搜索 + 开始对比），
  由弹层负责继续挑选、移除与跳转；不继续选可直接关闭，已选保留在篮子。
-->
<template>
  <el-button
    size="small"
    text
    class="compare-toggle"
    :class="{
      'is-active': active,
      'is-full': isFull && !active
    }"
    :title="buttonTitle"
    :aria-label="buttonLabel"
    aria-haspopup="dialog"
    :aria-expanded="dialogVisible"
    @click="onToggle"
  >
    <IconifyIconOffline
      :icon="active ? 'ep:check' : 'ep:plus'"
      class="compare-toggle__icon"
    />
    {{ buttonLabel }}
  </el-button>
  <CompareAddDialog v-model="dialogVisible" :kind="kind" />
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import { ElMessage } from "element-plus";
import { Icon as IconifyIconOffline } from "@iconify/vue";
import {
  useCompareBasket,
  COMPARE_LIMITS,
  COMPARE_KIND_LABELS,
  type CompareKind
} from "@/composables/compareBasket";
import CompareAddDialog from "@/components/CompareAddDialog/index.vue";

defineOptions({ name: "CompareToggle" });

const props = defineProps<{
  kind: CompareKind;
  symbol: string;
  /** 展示名称（详情页产品名）；写入篮子 names 供槽位 / Dock 展示，缺省回退 symbol */
  name?: string;
}>();

const basket = useCompareBasket();
const dialogVisible = ref(false);
const active = computed(() => basket.has(props.kind, props.symbol));
const limit = computed(() => COMPARE_LIMITS[props.kind]);
const isFull = computed(() => basket.countOf(props.kind) >= limit.value);
const fullReason = computed(
  () =>
    `最多对比 ${limit.value} 个${COMPARE_KIND_LABELS[props.kind]}，先移除一个`
);
const buttonLabel = computed(() =>
  active.value
    ? "已加入对比"
    : isFull.value
      ? `对比已满 ${limit.value} 个`
      : "对比"
);
const buttonTitle = computed(() =>
  isFull.value && !active.value ? fullReason.value : "打开对比并选择更多标的"
);

function onToggle() {
  if (!active.value) {
    const res = basket.toggle(props.kind, props.symbol);
    if (res.action === "limit") {
      ElMessage.warning(fullReason.value);
    } else if (res.action === "added") {
      basket.rememberName(props.kind, props.symbol, props.name ?? "");
    }
  } else if (props.name) {
    // 已加入但此前没记住名字（如自选行入口）时顺手补上，槽位 / Dock 显示名称
    basket.rememberName(props.kind, props.symbol, props.name);
  }
  // 已加入 / 已满都照样打开弹层：用户能看见已选并自行移除，而不是被按钮拦住
  dialogVisible.value = true;
}
</script>

<style scoped>
/* 交互元素键盘焦点：design.md 双环 --focus-ring */
.compare-toggle:focus-visible {
  outline: none;
  box-shadow: var(--focus-ring);
}

.compare-toggle {
  color: var(--text-secondary);
  transition:
    color 150ms ease,
    background-color 150ms ease;
}

.compare-toggle:hover {
  color: var(--brand-700);
  background-color: var(--brand-100);
}

.compare-toggle.is-active {
  font-weight: 600;
  color: var(--brand-700);
  background-color: var(--brand-100);
}

.compare-toggle.is-full {
  color: var(--text-tertiary-ink);
}
</style>
