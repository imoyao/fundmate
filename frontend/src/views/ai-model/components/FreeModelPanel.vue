<!--
  免费模型面板：OpenRouter 过滤后的免费模型目录 + 搜索 + 一键切换。
  数据与保存都由父页面（useAgentModels）持有，本组件只负责陈列与发出选择。
-->
<template>
  <section class="aim-card">
    <SectionHeader
      title="免费模型"
      info="来自 OpenRouter 的免费模型，已过滤非免费、非文本与过小上下文窗口的模型。"
    />
    <el-alert
      v-if="catalog && !catalog.free.configured"
      type="info"
      title="服务端未配置 OPENROUTER_API_KEY，免费模型暂不可用。"
      show-icon
      :closable="false"
    />
    <template v-else>
      <p v-if="catalog?.free.stale" class="aim-warning">
        免费模型目录刷新失败，当前显示的是缓存结果。
      </p>
      <el-input
        v-model="freeKeyword"
        class="aim-search"
        clearable
        placeholder="搜索免费模型名称或 ID"
        aria-label="搜索免费模型"
      />
      <div v-loading="loading" class="aim-free-list">
        <div
          v-for="m in filteredFreeModels"
          :key="m.id"
          class="aim-free-row"
          :class="{ 'is-active': isFreeActive(m.id) }"
        >
          <div class="aim-free-row__main">
            <p class="aim-free-row__name">{{ m.name || m.id }}</p>
            <p class="aim-free-row__meta">
              {{ m.id }}
              <template v-if="m.context_length">
                · 上下文 {{ formatContext(m.context_length) }}
              </template>
            </p>
          </div>
          <el-button
            size="small"
            :type="isFreeActive(m.id) ? 'primary' : 'default'"
            :loading="saving && isFreeActive(m.id)"
            @click="emit('use', m.id)"
          >
            {{ isFreeActive(m.id) ? "使用中" : "使用" }}
          </el-button>
        </div>
        <p v-if="filteredFreeModels.length === 0" class="aim-empty">
          {{
            catalog?.free.models.length
              ? "没有匹配的免费模型"
              : "暂无可用免费模型"
          }}
        </p>
      </div>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import type { AgentModelSelection, AgentModelsCatalog } from "@/api/agentLlm";

defineOptions({ name: "FreeModelPanel" });

const props = defineProps<{
  catalog: AgentModelsCatalog | null;
  selection: AgentModelSelection;
  loading: boolean;
  saving: boolean;
}>();

const emit = defineEmits<{ (e: "use", modelId: string): void }>();

const freeKeyword = ref("");

const filteredFreeModels = computed(() => {
  const kw = freeKeyword.value.trim().toLowerCase();
  const models = props.catalog?.free.models ?? [];
  if (!kw) return models;
  return models.filter(m =>
    `${m.name ?? ""} ${m.id ?? ""}`.toLowerCase().includes(kw)
  );
});

function isFreeActive(id: string): boolean {
  return (
    props.selection.kind === "openrouter_free" &&
    props.selection.model_id === id
  );
}

function formatContext(n: number): string {
  if (n >= 1000) return `${Math.round(n / 1000)}K`;
  return String(n);
}
</script>

<style scoped lang="scss">
.aim-card {
  padding: var(--space-4);
  background-color: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
}

.aim-warning {
  margin: 0 0 var(--space-2);
  font-size: var(--text-label);
  color: var(--color-warning-ink);
}

.aim-search {
  margin: var(--space-2) 0;
}

.aim-free-list {
  display: flex;
  flex-direction: column;
  gap: 2px;
  max-height: 320px;
  overflow-y: auto;
}

.aim-free-row {
  display: flex;
  gap: var(--space-3);
  align-items: center;
  justify-content: space-between;
  padding: 8px;
  border-radius: var(--radius-sm);

  &:hover {
    background-color: var(--bg-soft);
  }

  &.is-active {
    background-color: var(--brand-100);
  }
}

.aim-free-row__main {
  min-width: 0;
}

.aim-free-row__name {
  margin: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: var(--text-label);
  color: var(--text-primary);
  white-space: nowrap;
}

.aim-free-row__meta {
  margin: 2px 0 0;
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: var(--text-label);
  color: var(--text-tertiary);
  white-space: nowrap;
}

.aim-empty {
  margin: var(--space-3) 0;
  font-size: var(--text-label);
  color: var(--text-tertiary);
  text-align: center;
}
</style>
