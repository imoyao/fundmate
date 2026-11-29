<!--
  连接事实表（#3322 从 ProviderDetailDrawer 拆出）：认证方式 / 连接状态 / 有效期。

  为什么拆：抽屉加了「账本绑定」区块后顶到 402 行（页面规模阈值 400，只减不增）。
  这张表是最独立的一块——三个只读字段、零交互，拆出去比压缩注释实在。
-->
<template>
  <dl class="facts">
    <div>
      <dt>认证方式</dt>
      <dd>{{ authTypes.map(authLabel).join(" / ") }}</dd>
    </div>
    <div>
      <dt>连接状态</dt>
      <dd>{{ stateLabel }}</dd>
    </div>
    <div v-if="expiry">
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
  padding: var(--space-3);
  margin: 0;
  background-color: var(--bg-subtle);
  border-radius: var(--radius-md);
}

.facts > div {
  display: flex;
  gap: var(--space-3);
}

.facts dt {
  flex-shrink: 0;
  width: 72px;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.facts dd {
  margin: 0;
  font-size: var(--text-body);
  color: var(--text-primary);
}
</style>
