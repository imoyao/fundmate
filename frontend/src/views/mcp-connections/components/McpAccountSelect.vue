<!--
  McpAccountSelect · 上游账户下拉选择（按账户组分组，选项带账户名/ID/默认账本）。

  选项不再拼成一整串「名称（id）· 已绑 XX」：名称是主行、ID 是弱化等宽尾注、
  默认账本是一枚品牌浅底胶囊，长账本名截断并在 title 里给全称。
-->
<template>
  <el-select
    :model-value="modelValue || undefined"
    class="mcp-account-select"
    filterable
    :disabled="disabled"
    :placeholder="placeholder"
    :aria-label="ariaLabel"
    popper-class="mcp-account-select-popper"
    @update:model-value="onPick"
  >
    <el-option-group
      v-for="group in groups"
      :key="group.group"
      :label="group.label"
    >
      <el-option
        v-for="account in group.accounts"
        :key="accountKey(group.group, account.id)"
        :label="optionLabel(account)"
        :value="accountKey(group.group, account.id)"
      >
        <span class="mcp-acc-opt">
          <span class="mcp-acc-opt__name" :title="displayName(account)">{{
            displayName(account)
          }}</span>
          <span
            v-if="displayName(account) !== account.id"
            class="mcp-acc-opt__id"
            >{{ account.id }}</span
          >
          <span
            v-if="account.link"
            class="mcp-acc-opt__default"
            :title="boundTitle(account)"
            >{{ boundLabel(account) }}</span
          >
        </span>
      </el-option>
    </el-option-group>
    <template #empty>
      <p class="mcp-account-select__empty">该服务下没有可用上游账户</p>
    </template>
  </el-select>
</template>

<script setup lang="ts">
import type { McpAccountEntry, McpAccountGroup } from "@/api/mcp";

defineOptions({ name: "McpAccountSelect" });

withDefaults(
  defineProps<{
    /** 账户键 `${group}:${id}`；空串表示未选 */
    modelValue: string;
    groups: McpAccountGroup[];
    placeholder?: string;
    ariaLabel?: string;
    disabled?: boolean;
  }>(),
  {
    placeholder: "选择上游账户",
    ariaLabel: "选择上游账户",
    disabled: false
  }
);

const emit = defineEmits<{
  "update:modelValue": [value: string];
}>();

function accountKey(group: string, id: string): string {
  return `${group}:${id}`;
}

function displayName(account: McpAccountEntry): string {
  const name = (account.name || "").trim();
  return name && name !== account.id ? name : account.id;
}

function optionLabel(account: McpAccountEntry): string {
  const name = displayName(account);
  return name === account.id ? name : `${name}（${account.id}）`;
}

function boundLabel(account: McpAccountEntry): string {
  if (!account.link) return "";
  const name = account.link.ledger_name || `账本 #${account.link.ledger_id}`;
  return `默认 ${name}`;
}

function boundTitle(account: McpAccountEntry): string {
  return `默认账本：${boundLabel(account).replace(/^默认 /, "")}`;
}

function onPick(value: string | number | undefined): void {
  emit("update:modelValue", typeof value === "string" ? value : "");
}
</script>

<style scoped>
.mcp-account-select {
  width: 100%;
}

.mcp-account-select__empty {
  padding: var(--space-3);
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
  text-align: center;
}
</style>

<!-- 下拉浮层被 teleport 到 body，scoped 样式命不中，按 popper-class 限定作用域 -->
<style>
.mcp-account-select-popper.el-popper {
  border-color: var(--border-light);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-float);
}

.mcp-account-select-popper .el-select-dropdown__list {
  padding: 6px;
}

.mcp-account-select-popper .el-select-group__title {
  padding: 10px 10px 4px;
  font-size: var(--text-label);
  font-weight: 500;
  line-height: 18px;
  color: var(--text-tertiary-ink);
}

.mcp-account-select-popper .el-select-group__wrap:not(:last-of-type) {
  padding-bottom: 4px;
  margin-bottom: 4px;
  border-bottom: 1px solid var(--border-subtle);
}

.mcp-account-select-popper .el-select-dropdown__item {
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

.mcp-account-select-popper .el-select-dropdown__item.is-hovering,
.mcp-account-select-popper .el-select-dropdown__item:hover {
  background-color: var(--bg-hover);
}

.mcp-account-select-popper .el-select-dropdown__item.is-selected {
  font-weight: 500;
  color: var(--text-primary);
  background-color: var(--brand-100);
}

.mcp-account-select-popper .mcp-acc-opt {
  display: flex;
  gap: 8px;
  align-items: center;
  width: 100%;
  min-width: 0;
}

.mcp-account-select-popper .mcp-acc-opt__name {
  flex: 0 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: var(--text-small);
  font-weight: 500;
  color: var(--text-primary);
  white-space: nowrap;
}

.mcp-account-select-popper .mcp-acc-opt__id {
  flex: 0 0 auto;
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}

.mcp-account-select-popper .mcp-acc-opt__default {
  flex: 0 1 auto;
  min-width: 0;
  max-width: 150px;
  padding: 1px 8px;
  margin-left: auto;
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: var(--text-label);
  font-weight: 500;
  line-height: 18px;
  color: var(--brand-ink);
  white-space: nowrap;
  background-color: var(--brand-100);
  border-radius: var(--radius-pill);
}
</style>
