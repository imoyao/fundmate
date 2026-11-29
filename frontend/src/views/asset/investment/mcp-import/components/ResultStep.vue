<!--
  同步导入 · 第 3 步：结果（#3328）。

  只报事实：导入了几笔、跳过几笔（本地已有 / 重复提交）、有多少行还需要人工处理。
  「跳过」不是失败——它恰恰说明幂等生效了；文案必须让用户看懂这点，否则会以为
  自己点丢了数据。
-->
<template>
  <section class="flow-result">
    <el-alert
      :type="result.imported > 0 ? 'success' : 'info'"
      :title="title"
      :closable="false"
      show-icon
    />

    <dl class="flow-result__grid">
      <div>
        <dt>已导入</dt>
        <dd>{{ result.imported }} 笔</dd>
      </div>
      <div v-if="result.skipped">
        <dt>跳过</dt>
        <dd>{{ result.skipped }} 笔</dd>
      </div>
      <div v-if="result.orphan_count">
        <dt>无持仓关联</dt>
        <dd>{{ result.orphan_count }} 笔</dd>
      </div>
    </dl>

    <p v-if="result.skipped" class="flow-result__note">
      跳过的是「本地已有同一笔」或「重复提交」——幂等生效，不是丢数据。
    </p>

    <details v-if="result.errors.length" class="flow-result__errors">
      <summary>
        还有 {{ result.errors.length }} 行没能导入，需要人工处理
      </summary>
      <ul>
        <li v-for="(item, index) in result.errors" :key="index">
          {{ item.symbol || item.name || "—" }}：{{ item.error }}
        </li>
      </ul>
    </details>

    <div class="flow-result__actions">
      <el-button @click="emit('back-to-reconcile')">回到对账</el-button>
      <el-button @click="emit('restart')">再导一批</el-button>
      <el-button type="primary" @click="emit('open-ledger')">
        打开账本看持仓
      </el-button>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed } from "vue";
import type { McpFlowCommitResult } from "@/api/mcp";

defineOptions({ name: "McpFlowResultStep" });

const props = defineProps<{ result: McpFlowCommitResult }>();

const emit = defineEmits<{
  restart: [];
  "back-to-reconcile": [];
  "open-ledger": [];
}>();

const title = computed(() =>
  props.result.imported > 0
    ? `已导入 ${props.result.imported} 笔，持仓与成本按流水重算`
    : "这批没有新的可导入流水（都与本地已有记录重复）"
);
</script>

<style scoped>
.flow-result__grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: var(--space-3);
  padding: var(--space-3);
  margin: var(--space-3) 0 0;
  background-color: var(--bg-subtle);
  border-radius: var(--radius-md);
}

.flow-result__grid dt {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.flow-result__grid dd {
  margin: var(--space-1) 0 0;
  font-size: var(--text-body);
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.flow-result__note {
  margin: var(--space-2) 0 0;
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.flow-result__errors {
  margin-top: var(--space-3);
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.flow-result__errors summary {
  cursor: pointer;
}

.flow-result__errors ul {
  padding-left: var(--space-4);
  margin: var(--space-2) 0 0;
  line-height: 1.7;
}

.flow-result__actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  justify-content: flex-end;
  margin-top: var(--space-4);
}
</style>
