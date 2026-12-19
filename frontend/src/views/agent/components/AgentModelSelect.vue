<!--
  输入区快捷模型选择器：不离开对话即可切换系统默认 / OpenRouter 免费模型 / 自定义 BYOK。
  完整管理（新增配置、探查模型、测试连接）在 /settings/ai-model。
-->
<template>
  <el-popover
    v-model:visible="open"
    placement="top-start"
    :width="320"
    trigger="click"
    popper-class="agent-model-popover"
  >
    <template #reference>
      <button
        type="button"
        class="chat-model-btn"
        :disabled="saving"
        :title="`当前模型：${currentLabel}`"
        aria-label="选择本轮使用的模型"
      >
        <span class="chat-model-btn__label">{{ currentLabel }}</span>
        <el-icon class="chat-model-btn__caret" aria-hidden="true">
          <ArrowDown />
        </el-icon>
      </button>
    </template>

    <div class="model-panel">
      <div class="model-panel__head">
        <span>选择模型</span>
        <button
          type="button"
          class="model-panel__link"
          @click="goSettings"
        >
          管理模型
        </button>
      </div>

      <p v-if="loadError" class="model-panel__hint is-error">
        {{ loadError }}
      </p>

      <button
        type="button"
        class="model-item"
        :class="{ 'is-active': selection.kind === 'system' }"
        @click="pick({ kind: 'system' })"
      >
        <span class="model-item__name">系统默认</span>
        <span v-if="selection.kind === 'system'" class="model-item__check">
          当前
        </span>
      </button>

      <div class="model-panel__section">
        <div class="model-panel__section-title">
          <span>免费模型</span>
          <span v-if="freeQuota" class="model-panel__quota">
            今日剩余 {{ freeQuota.remaining }}/{{ freeQuota.quota }}
          </span>
        </div>
        <el-input
          v-if="freeModels.length > 6"
          v-model="keyword"
          size="small"
          clearable
          placeholder="搜索免费模型"
          aria-label="搜索免费模型"
        />
        <p
          v-if="!catalog?.free.configured"
          class="model-panel__hint"
        >
          服务端未开启免费模型
        </p>
        <p
          v-else-if="freeModels.length === 0"
          class="model-panel__hint"
        >
          暂无可用免费模型
        </p>
        <div v-else class="model-panel__list">
          <button
            v-for="m in filteredFreeModels"
            :key="m.id"
            type="button"
            class="model-item"
            :class="{
              'is-active':
                selection.kind === 'openrouter_free' &&
                selection.model_id === m.id
            }"
            :title="m.id"
            @click="pick({ kind: 'openrouter_free', model: m.id })"
          >
            <span class="model-item__name">{{ m.name || m.id }}</span>
            <span class="model-item__meta">{{ m.id }}</span>
          </button>
          <p v-if="filteredFreeModels.length === 0" class="model-panel__hint">
            没有匹配的免费模型
          </p>
        </div>
      </div>

      <div class="model-panel__section">
        <div class="model-panel__section-title">
          <span>我的自定义模型</span>
        </div>
        <p v-if="!catalog?.custom.length" class="model-panel__hint">
          还没有自定义配置，可在「管理模型」中填写厂商与 Key
        </p>
        <div v-else class="model-panel__list">
          <button
            v-for="c in catalog.custom"
            :key="c.id"
            type="button"
            class="model-item"
            :class="{
              'is-active':
                selection.kind === 'custom' && selection.config_id === c.id
            }"
            :title="`${c.name} · ${c.model_id}`"
            @click="pick({ kind: 'custom', config_id: c.id })"
          >
            <span class="model-item__name">{{ c.name }}</span>
            <span class="model-item__meta">{{ c.model_id }}</span>
          </button>
        </div>
      </div>
    </div>
  </el-popover>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { ArrowDown } from "@element-plus/icons-vue";
import type {
  AgentModelSelection,
  AgentModelSelectionPayload,
  AgentModelsCatalog
} from "@/api/agentLlm";

defineOptions({ name: "AgentModelSelect" });

const props = defineProps<{
  selection: AgentModelSelection;
  currentLabel: string;
  catalog: AgentModelsCatalog | null;
  loadError?: string;
  saving?: boolean;
}>();

const emit = defineEmits<{
  (e: "select", payload: AgentModelSelectionPayload): void;
  (e: "open-settings"): void;
}>();

const open = ref(false);
const keyword = ref("");

const freeModels = computed(() => props.catalog?.free.models ?? []);
const freeQuota = computed(() => {
  const q = props.catalog?.free_quota;
  if (!q || q.quota <= 0) return null;
  return q;
});
const filteredFreeModels = computed(() => {
  const kw = keyword.value.trim().toLowerCase();
  if (!kw) return freeModels.value;
  return freeModels.value.filter(m =>
    `${m.name ?? ""} ${m.id ?? ""}`.toLowerCase().includes(kw)
  );
});

watch(open, visible => {
  if (!visible) keyword.value = "";
});

function pick(payload: AgentModelSelectionPayload): void {
  if (props.saving) return;
  const sel = props.selection;
  const same =
    (payload.kind === "system" && sel.kind === "system") ||
    (payload.kind === "openrouter_free" &&
      sel.kind === "openrouter_free" &&
      sel.model_id === payload.model) ||
    (payload.kind === "custom" &&
      sel.kind === "custom" &&
      sel.config_id === payload.config_id);
  if (same) {
    open.value = false;
    return;
  }
  emit("select", payload);
  open.value = false;
}

function goSettings(): void {
  open.value = false;
  emit("open-settings");
}
</script>

<style lang="scss" scoped>
.chat-model-btn {
  display: inline-flex;
  flex: 0 1 auto;
  gap: 2px;
  align-items: center;
  max-width: 132px;
  height: 32px;
  padding: 0 8px;
  font-size: var(--text-label);
  color: var(--text-secondary);
  white-space: nowrap;
  cursor: pointer;
  background-color: transparent;
  border: 1px solid transparent;
  border-radius: var(--radius-pill);
  transition:
    background-color 0.15s ease,
    color 0.15s ease;

  &:hover:not(:disabled) {
    color: var(--text-primary);
    background-color: var(--bg-hover);
  }

  &:focus-visible {
    outline: 2px solid var(--brand-800);
    outline-offset: 1px;
  }

  &:disabled {
    cursor: default;
    opacity: 0.6;
  }
}

.chat-model-btn__label {
  overflow: hidden;
  text-overflow: ellipsis;
}

.chat-model-btn__caret {
  flex: 0 0 auto;
  font-size: 12px;
}

.model-panel {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.model-panel__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: var(--text-label);
  font-weight: 500;
  color: var(--text-primary);
}

.model-panel__link {
  padding: 0;
  font-size: var(--text-label);
  color: var(--brand-ink);
  cursor: pointer;
  background: none;
  border: none;

  &:hover {
    opacity: 0.8;
  }
}

.model-panel__section {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding-top: 8px;
  border-top: 1px solid var(--border-light);
}

.model-panel__section-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12px;
  color: var(--text-tertiary);
}

.model-panel__quota {
  color: var(--text-tertiary);
}

.model-panel__list {
  display: flex;
  flex-direction: column;
  gap: 2px;
  max-height: 220px;
  overflow-y: auto;
}

.model-panel__hint {
  margin: 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--text-tertiary);
}

.model-panel__hint.is-error {
  color: var(--danger);
}

.model-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
  align-items: flex-start;
  width: 100%;
  padding: 7px 8px;
  text-align: left;
  cursor: pointer;
  background: transparent;
  border: none;
  border-radius: var(--radius-sm);

  &:hover {
    background-color: var(--bg-hover);
  }

  &.is-active {
    background-color: var(--brand-100);
  }
}

.model-item__name {
  max-width: 100%;
  overflow: hidden;
  font-size: var(--text-label);
  color: var(--text-primary);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.model-item__meta {
  max-width: 100%;
  overflow: hidden;
  font-size: 12px;
  color: var(--text-tertiary);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.model-item__check {
  font-size: 12px;
  color: var(--brand-ink);
}
</style>
