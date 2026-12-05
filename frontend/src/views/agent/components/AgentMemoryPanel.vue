<!--
  长期记忆面板（D149）：自包含的「触发按钮 + 抽屉 + 列表」。

  为什么自包含：`index.vue` 已 389 行、逼近 check_vue_size 的 400 行门禁，
  把抽屉状态放进去会把「加一个入口」变成「顺手拆页面」。组件自己管开关，
  父级只负责挂载，零 props、零事件。

  列表只读可删、**不可编辑**：记忆由对话里的规则抽取产生（「以后简洁点」），
  服务端没有写端点——面板里给个编辑框就等于绕过白名单，与 D124 相反。
-->
<template>
  <el-button class="agent-memory-trigger" text size="small" @click="open">
    <el-icon class="agent-memory-trigger__icon"><Collection /></el-icon>
    记忆
  </el-button>

  <el-drawer
    v-model="visible"
    title="账本精灵的记忆"
    direction="rtl"
    size="360px"
    class="agent-memory-drawer"
  >
    <div v-if="visible" class="agent-memory">
      <p class="agent-memory__intro">
        你聊过的偏好会被记住，跨会话生效。比如「以后回答简洁点」「我更关心回撤」。
      </p>

      <p v-if="loading" class="agent-memory__hint">加载中…</p>

      <div v-else-if="!items.length" class="agent-memory__empty">
        <p class="agent-memory__empty-title">还没有记住任何偏好</p>
        <p class="agent-memory__hint">
          在对话里说「以后简洁点」「记住：我做外贸」这类话，账本精灵会自动记下来。
        </p>
      </div>

      <ul v-else class="agent-memory__list">
        <li v-for="item in items" :key="item.id" class="agent-memory__item">
          <div class="agent-memory__row">
            <span class="agent-memory__label">{{ item.label }}</span>
            <el-button link type="danger" size="small" @click="remove(item)">
              删除
            </el-button>
          </div>
          <p class="agent-memory__value">{{ display(item.value) }}</p>
          <p class="agent-memory__meta">
            已生效 {{ item.hit_count }} 次 · {{ formatDate(item.last_used_at) }}
          </p>
        </li>
      </ul>

      <el-button
        v-if="items.length"
        class="agent-memory__clear"
        size="small"
        @click="clearAll"
      >
        全部清除
      </el-button>
    </div>
  </el-drawer>
</template>

<script setup lang="ts">
import { ref } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { Collection } from "@element-plus/icons-vue";
import {
  clearAgentMemories,
  deleteAgentMemory,
  listAgentMemories,
  type AgentMemoryItem
} from "@/api/agent";

const visible = ref(false);
const loading = ref(false);
const items = ref<AgentMemoryItem[]>([]);

async function open() {
  visible.value = true;
  await load();
}

async function load() {
  loading.value = true;
  try {
    const resp = await listAgentMemories();
    items.value = resp.data ?? [];
  } catch {
    // 全局拦截器已提示；面板保持上一次内容，不把错误态做成空态（那会让人以为记忆被清了）
  } finally {
    loading.value = false;
  }
}

function display(value: AgentMemoryItem["value"]) {
  return Array.isArray(value) ? value.join("、") : value;
}

function formatDate(iso: string | null) {
  return iso ? iso.slice(0, 10) : "尚未生效";
}

async function remove(item: AgentMemoryItem) {
  try {
    await deleteAgentMemory(item.id);
    items.value = items.value.filter(row => row.id !== item.id);
    ElMessage.success("已删除");
  } catch {
    // 404 表示已被别处删掉：刷新一次让列表与库一致
    await load();
  }
}

async function clearAll() {
  try {
    await ElMessageBox.confirm(
      `将删除全部 ${items.value.length} 条记忆，且无法恢复。`,
      "全部清除",
      { type: "warning", confirmButtonText: "清除", cancelButtonText: "取消" }
    );
  } catch {
    return; // 用户取消
  }
  try {
    const resp = await clearAgentMemories();
    items.value = [];
    ElMessage.success(`已清除 ${resp.data?.deleted ?? 0} 条记忆`);
  } catch {
    await load();
  }
}
</script>

<style scoped>
.agent-memory-trigger__icon {
  margin-right: 4px;
}

.agent-memory__intro {
  margin: 0 0 16px;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--el-text-color-secondary);
}

.agent-memory__hint {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--el-text-color-secondary);
}

.agent-memory__empty {
  padding: 24px 0;
}

.agent-memory__empty-title {
  margin: 0 0 6px;
  font-size: var(--text-small);
  color: var(--el-text-color-primary);
}

.agent-memory__list {
  padding: 0;
  margin: 0;
  list-style: none;
}

.agent-memory__item {
  padding: 12px 0;
  border-bottom: 1px solid var(--el-border-color-lighter);
}

.agent-memory__row {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.agent-memory__label {
  font-size: var(--text-label);
  font-weight: 500;
  color: var(--el-text-color-primary);
}

.agent-memory__value {
  margin: 4px 0 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--el-text-color-regular);
  word-break: break-word;
}

.agent-memory__meta {
  margin: 4px 0 0;
  font-size: var(--text-label);
  color: var(--el-text-color-secondary);
}

.agent-memory__clear {
  margin-top: 16px;
}
</style>
