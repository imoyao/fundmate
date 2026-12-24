<!--
  LedgerSelect · 本地账本下拉选择（通用件）。

  为什么抽通用件：连接抽屉「设置默认账本」与对账页入口选择都要选本地账本。
  之前两处各自用 `el-select` + 拼字符串（「支付宝 · 基」）渲染，既把徽标退化成
  纯文字，也丢了全站统一的账户徽标语言。这里统一走 `AssetTypeBadge`（渠道类别
  优先）+ 自绘下拉行；浮层样式在文件末尾非 scoped 块按 popper-class 限定。
-->
<template>
  <el-select
    :model-value="modelValue ?? undefined"
    class="ledger-select"
    filterable
    :disabled="disabled"
    :placeholder="placeholder"
    :aria-label="ariaLabel"
    popper-class="ledger-select-popper"
    @update:model-value="onPick"
  >
    <el-option
      v-for="ledger in ledgers"
      :key="ledger.id"
      :label="ledger.name"
      :value="ledger.id"
    >
      <span class="ledger-opt">
        <AssetTypeBadge
          :channel-category="ledger.channel_category ?? undefined"
          :type="ledger.ledger_type"
          variant="light"
        />
        <span class="ledger-opt__name" :title="ledger.name">{{
          ledger.name
        }}</span>
        <span v-if="ledger.owner_member_name" class="ledger-opt__owner">{{
          ledger.owner_member_name
        }}</span>
      </span>
    </el-option>
    <template #empty>
      <p class="ledger-select__empty">没有匹配的账本</p>
    </template>
  </el-select>
</template>

<script setup lang="ts">
import AssetTypeBadge from "@/components/AssetTypeBadge/index.vue";
import type { LedgerListItem } from "@/api/ledger";

defineOptions({ name: "LedgerSelect" });

withDefaults(
  defineProps<{
    modelValue: number | null;
    ledgers: LedgerListItem[];
    placeholder?: string;
    ariaLabel?: string;
    disabled?: boolean;
  }>(),
  {
    placeholder: "选择本地账本",
    ariaLabel: "选择本地账本",
    disabled: false
  }
);

const emit = defineEmits<{
  "update:modelValue": [value: number | null];
}>();

function onPick(value: number | string | undefined): void {
  emit("update:modelValue", typeof value === "number" ? value : null);
}
</script>

<style scoped>
.ledger-select {
  width: 100%;
}

.ledger-select__empty {
  padding: var(--space-3);
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
  text-align: center;
}

/* 下拉行内容（teleport 后仍带 scoped 属性，这里只负责行内布局） */
.ledger-opt {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  width: 100%;
  min-width: 0;
}

.ledger-opt__name {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ledger-opt__owner {
  flex: 0 0 auto;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}
</style>

<!-- 下拉浮层被 teleport 到 body，scoped 样式命不中，按 popper-class 限定作用域 -->
<style>
.ledger-select-popper.el-popper {
  border-color: var(--border-light);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-float);
}

.ledger-select-popper .el-select-dropdown__list {
  padding: 6px;
}

.ledger-select-popper .el-select-dropdown__item {
  display: flex;
  align-items: center;
  height: auto;
  min-height: 40px;
  padding: 8px 10px;
  margin: 2px 0;
  font-size: var(--text-small);
  font-weight: 500;
  line-height: normal;
  color: var(--text-primary);
  white-space: normal;
  border-radius: var(--radius-sm);
}

.ledger-select-popper .el-select-dropdown__item.is-hovering,
.ledger-select-popper .el-select-dropdown__item:hover {
  background-color: var(--bg-hover);
}

.ledger-select-popper .el-select-dropdown__item.is-selected {
  font-weight: 500;
  color: var(--text-primary);
  background-color: var(--brand-100);
}
</style>
