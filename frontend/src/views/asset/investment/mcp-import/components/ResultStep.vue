<!--
  同步导入 · 第 3 步：结果（#3328 / UI 重设计 #3332）。

  两列布局：左列给「做完了吗 / 接下来做什么」，右列给「哪些行还需要处理」。
  与预览步保持同一节奏——左决策、右详情。

  只报事实：导入了几笔、跳过几笔（本地已有 / 重复提交）、有多少行还需要人工处理。
  「跳过」不是失败——它恰恰说明幂等生效了；文案必须让用户看懂这点，否则会以为
  自己点丢了数据。
-->
<template>
  <ImportFlowColumns side-width="340px">
    <ImportFlowCard class="result-side">
      <div class="result-status" :class="{ 'is-empty': !result.imported }">
        <span class="result-status__mark">{{
          result.imported ? "✓" : "—"
        }}</span>
        <h2 class="result-status__title">{{ title }}</h2>
      </div>

      <dl class="result-numbers">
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

      <p v-if="result.skipped" class="result-skip-note">
        跳过的是「本地已有同一笔」或「重复提交」——幂等生效，不是丢数据。
      </p>

      <div class="result-actions">
        <el-button type="primary" size="large" @click="emit('open-ledger')">
          打开账本看持仓
        </el-button>
        <el-button @click="emit('restart')">再导一批</el-button>
        <el-button @click="emit('back-to-reconcile')">回到对账</el-button>
      </div>
    </ImportFlowCard>

    <ImportFlowCard title="处理详情" class="result-main">
      <p class="result-main__lead">
        持仓与成本已按本次导入的流水重算。「无持仓关联」的流水已记入账本，
        但账本里还没有对应标的的持仓，可在账本页补建。
      </p>

      <details v-if="result.errors.length" class="result-errors">
        <summary>
          还有 {{ result.errors.length }} 行没能导入，需要人工处理
        </summary>
        <div class="result-errors__scroll">
          <table>
            <thead>
              <tr>
                <th>标的</th>
                <th>原因</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(item, index) in result.errors" :key="index">
                <td class="result-errors__symbol">
                  {{ item.symbol || item.name || "—" }}
                </td>
                <td>{{ item.error }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </details>

      <p v-else class="result-main__all-good">没有需要人工处理的行。</p>
    </ImportFlowCard>
  </ImportFlowColumns>
</template>

<script setup lang="ts">
import { computed } from "vue";
import type { McpFlowCommitResult } from "@/api/mcp";
import ImportFlowCard from "@/views/asset/investment/import/components/ImportFlowCard.vue";
import ImportFlowColumns from "@/views/asset/investment/import/components/ImportFlowColumns.vue";

defineOptions({ name: "McpFlowResultStep" });

const props = defineProps<{ result: McpFlowCommitResult }>();

const emit = defineEmits<{
  restart: [];
  "back-to-reconcile": [];
  "open-ledger": [];
}>();

const title = computed(() =>
  props.result.imported > 0
    ? `已导入 ${props.result.imported} 笔`
    : "这批没有新的可导入流水"
);
</script>

<style scoped lang="scss">
.result-status {
  display: flex;
  gap: var(--space-3);
  align-items: center;
  padding-bottom: var(--space-3);
  border-bottom: 1px solid var(--divider-default);
}

.result-status__mark {
  display: grid;
  flex: none;
  place-items: center;
  width: 36px;
  height: 36px;
  font-size: var(--text-title);
  color: var(--text-inverse);
  background-color: var(--color-success-ink);
  border-radius: 50%;
}

.result-status.is-empty .result-status__mark {
  background-color: var(--text-tertiary);
}

.result-status__title {
  margin: 0;
  font-size: var(--text-label);
  font-weight: 600;
  line-height: 1.5;
  color: var(--text-primary);
}

.result-numbers {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(90px, 1fr));
  gap: var(--space-3);
  padding: var(--space-4) 0;
  margin: 0;

  dt {
    font-size: var(--text-label);
    color: var(--text-tertiary-ink);
  }

  dd {
    margin: var(--space-1) 0 0;
    font-size: var(--text-title);
    font-variant-numeric: tabular-nums;
    color: var(--text-primary);
  }
}

.result-skip-note {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);
}

.result-actions {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  margin-top: var(--space-4);

  // Element Plus 的相邻按钮间距是横向设计的，竖排时会把第二个按钮起整体右移
  :deep(.el-button + .el-button) {
    margin-left: 0;
  }
}

.result-main__lead {
  margin: 0 0 var(--space-3);
  font-size: var(--text-label);
  line-height: 1.7;
  color: var(--text-secondary);
}

.result-errors {
  font-size: var(--text-label);
  color: var(--text-secondary);

  summary {
    cursor: pointer;
  }

  &__scroll {
    max-height: 320px;
    margin-top: var(--space-2);
    overflow: auto;
    border: 1px solid var(--border-subtle);
    border-radius: var(--radius-md);
  }

  table {
    width: 100%;
    text-align: left;
    border-collapse: collapse;
  }

  th,
  td {
    padding: var(--space-2) var(--space-3);
    border-bottom: 1px solid var(--border-subtle);
  }

  th {
    position: sticky;
    top: 0;
    font-weight: 600;
    color: var(--text-primary);
    background-color: var(--bg-subtle);
  }

  tbody tr:last-child td {
    border-bottom: 0;
  }

  &__symbol {
    width: 140px;
    font-variant-numeric: tabular-nums;
    color: var(--text-primary);
    overflow-wrap: anywhere;
  }
}

.result-main__all-good {
  margin: 0;
  font-size: var(--text-label);
  color: var(--color-success-ink);
}
</style>
