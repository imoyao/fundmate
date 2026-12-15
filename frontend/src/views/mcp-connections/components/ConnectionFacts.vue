<!--
  连接事实表（#3322 从 ProviderDetailDrawer 拆出）：认证方式 / 连接状态 / 有效期。

  字阶与抽屉内其他区块统一：标签 13/400 次要色，值 14/500 主色。
-->
<template>
  <dl class="facts">
    <div class="facts__row">
      <dt>认证方式</dt>
      <dd>{{ authTypes.map(authLabel).join(" / ") }}</dd>
    </div>
    <div class="facts__row">
      <dt>连接状态</dt>
      <dd>{{ stateLabel }}</dd>
    </div>
    <div v-if="expiry" class="facts__row">
      <dt>有效期</dt>
      <dd>{{ expiry }}</dd>
    </div>
  </dl>
</template>

<script setup lang="ts">
import { authLabel } from "../mcpServices";

defineOptions({ name: "McpConnectionFacts" });

defineProps<{
  authTypes: string[];
  stateLabel: string;
  /** 已格式化的人话（「授权有效期至 11/30 09:00」），空串则不显示该行 */
  expiry: string;
}>();
</script>

<style scoped>
.facts {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: var(--space-3) var(--space-4);
  margin: 0;
  background-color: var(--bg-subtle);
  border-radius: var(--radius-md);
}

.facts__row {
  display: flex;
  gap: var(--space-3);
  align-items: baseline;
}

.facts dt {
  flex-shrink: 0;
  width: 64px;
  font-size: var(--text-label);
  line-height: 20px;
  color: var(--text-secondary);
}

.facts dd {
  flex: 1;
  min-width: 0;
  margin: 0;
  font-size: var(--text-small);
  font-weight: 500;
  line-height: 20px;
  color: var(--text-primary);
  overflow-wrap: anywhere;
}
</style>
