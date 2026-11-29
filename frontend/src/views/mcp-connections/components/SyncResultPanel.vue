<!--
  同步结果面板（#3315）：从 SyncDialog 拆出（#3304 走查向导 + #3315 绑定段
  两轮加内容后主文件顶破 400 行闸门）。

  纯展示 + 动作转发：置信度结论 / 差异摘要 / 数据预览 / 三个动作按钮。
  「仍要导入」的二次确认弹窗留在宿主（业务决策不进展示层），这里只发事件。
-->
<template>
  <div>
    <el-alert
      v-if="result.confidence === 'high'"
      type="success"
      :title="healthyText"
      :closable="false"
      show-icon
    />
    <el-alert
      v-else
      type="warning"
      title="检测到数据与所选账户可能不匹配，默认不导入"
      :closable="false"
      show-icon
    />

    <ul v-if="result.reasons.length" class="sync-reasons">
      <li v-for="reason in result.reasons" :key="reason">{{ reason }}</li>
    </ul>

    <div v-if="result.items.length" class="sync-preview">
      <div class="sync-preview__head">
        <span>数据预览（前 {{ result.items.length }} 笔）</span>
        <span v-if="totalAssetText">{{ totalAssetText }}</span>
      </div>
      <ul class="sync-preview__list">
        <li
          v-for="(item, index) in result.items"
          :key="`${item.code ?? 'unknown'}-${index}`"
        >
          <span class="sync-preview__name">
            {{ item.name || item.code || "（未识别条目）" }}
          </span>
          <span v-if="item.marketValue" class="sync-preview__value">
            ¥{{ item.marketValue }}
          </span>
        </li>
      </ul>
    </div>

    <div class="sync-footer">
      <el-button @click="emit('retry')">换账户重试</el-button>
      <el-button
        v-if="result.confidence === 'low' && !result.imported"
        type="warning"
        :loading="syncing"
        @click="emit('force')"
      >
        仍要导入
      </el-button>
      <el-button v-if="result.imported" type="primary" @click="emit('done')">
        完成
      </el-button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import type { McpSyncResult } from "@/api/mcp";

defineOptions({ name: "McpSyncResultPanel" });

const props = defineProps<{
  result: McpSyncResult;
  syncing: boolean;
}>();

const emit = defineEmits<{
  /** 低置信「仍要导入」：二次确认在宿主 */
  force: [];
  /** 换账户重试 */
  retry: [];
  /** 导入成功后收尾 */
  done: [];
}>();

const totalAssetText = computed(() => {
  const value = props.result.summary?.totalAsset;
  if (typeof value !== "number" || !Number.isFinite(value)) return "";
  return `总资产 ¥${value.toLocaleString("zh-CN", { minimumFractionDigits: 2 })}`;
});

const healthyText = computed(() => {
  const summary = props.result.summary;
  if (!summary) return "校验通过";
  return `校验通过：${summary.count} 笔数据，与本地持仓重合 ${summary.overlap} 笔`;
});
</script>

<style scoped>
.sync-reasons {
  padding-left: var(--space-5);
  margin: var(--space-3) 0 0;
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.sync-preview {
  margin-top: var(--space-3);
  overflow: hidden;
  background-color: var(--bg-subtle);
  border-radius: 10px;
}

.sync-preview__head {
  display: flex;
  justify-content: space-between;
  padding: var(--space-2) var(--space-3);
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.sync-preview__list {
  max-height: 220px;
  padding: 0 var(--space-3) var(--space-2);
  margin: 0;
  overflow-y: auto;
  list-style: none;
}

.sync-preview__list li {
  display: flex;
  justify-content: space-between;
  padding: var(--space-1) 0;
  font-size: var(--text-label);
  color: var(--text-primary);
}

.sync-preview__value {
  color: var(--text-secondary);
}

.sync-footer {
  display: flex;
  gap: var(--space-2);
  justify-content: flex-end;
  margin-top: var(--space-4);
}
</style>
