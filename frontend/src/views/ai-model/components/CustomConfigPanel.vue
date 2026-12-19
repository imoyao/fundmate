<!--
  自定义模型（BYOK）列表面板：展示已保存配置并提供使用 / 测试 / 编辑 / 删除入口。
  增删改与连通性测试的副作用仍由父页面统一处理（保存后重拉目录）。
-->
<template>
  <section class="aim-card">
    <SectionHeader
      title="我的自定义模型"
      info="填写任意 OpenAI 兼容厂商地址、模型 ID 与自己的 Key；结果质量取决于所选模型。"
    />
    <div class="aim-custom-head">
      <span class="aim-hint">
        自定义模型由你的 Key 直接向厂商计费，平台不保存明文 Key。
      </span>
      <el-button type="primary" size="small" @click="emit('create')">
        新增配置
      </el-button>
    </div>
    <div v-if="configs.length" class="aim-config-list">
      <div
        v-for="c in configs"
        :key="c.id"
        class="aim-config"
        :class="{ 'is-active': isActive(c.id) }"
      >
        <div class="aim-config__main">
          <p class="aim-config__name">
            {{ c.name }}
            <span v-if="isActive(c.id)" class="aim-config__badge">使用中</span>
          </p>
          <p class="aim-config__meta">{{ c.model_id }} · {{ c.base_url }}</p>
          <p class="aim-config__meta">
            Key {{ c.api_key_masked }} ·
            {{
              c.supports_response_format
                ? "支持 response_format"
                : "未声明 response_format"
            }}
          </p>
        </div>
        <div class="aim-config__actions">
          <el-button
            size="small"
            :type="isActive(c.id) ? 'primary' : 'default'"
            :loading="saving && isActive(c.id)"
            @click="emit('use', c.id)"
          >
            {{ isActive(c.id) ? "使用中" : "使用" }}
          </el-button>
          <el-button
            size="small"
            :loading="testingId === c.id"
            @click="emit('test', c)"
          >
            测试
          </el-button>
          <el-button size="small" @click="emit('edit', c)">编辑</el-button>
          <el-button size="small" @click="emit('remove', c)">删除</el-button>
        </div>
      </div>
    </div>
    <p v-else class="aim-empty">
      还没有自定义配置。新增后可在对话页输入区随时切换。
    </p>
  </section>
</template>

<script setup lang="ts">
import SectionHeader from "@/components/SectionHeader/index.vue";
import type { AgentLlmConfig, AgentModelSelection } from "@/api/agentLlm";

defineOptions({ name: "CustomModelPanel" });

const props = defineProps<{
  configs: AgentLlmConfig[];
  selection: AgentModelSelection;
  saving: boolean;
  testingId: number | null;
}>();

const emit = defineEmits<{
  (e: "create"): void;
  (e: "use", configId: number): void;
  (e: "test", config: AgentLlmConfig): void;
  (e: "edit", config: AgentLlmConfig): void;
  (e: "remove", config: AgentLlmConfig): void;
}>();

function isActive(id: number): boolean {
  return props.selection.kind === "custom" && props.selection.config_id === id;
}
</script>

<style scoped lang="scss">
.aim-card {
  padding: var(--space-4);
  background-color: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
}

.aim-hint {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-tertiary);
}

.aim-custom-head {
  display: flex;
  gap: var(--space-3);
  align-items: center;
  justify-content: space-between;
  margin-bottom: var(--space-2);
}

.aim-config-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.aim-config {
  display: flex;
  gap: var(--space-3);
  align-items: center;
  justify-content: space-between;
  padding: var(--space-3);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-sm);

  &.is-active {
    background-color: var(--brand-100);
    border-color: var(--brand-400);
  }
}

.aim-config__main {
  min-width: 0;
}

.aim-config__name {
  margin: 0;
  font-size: var(--text-body);
  font-weight: 500;
  color: var(--text-primary);
}

.aim-config__badge {
  margin-left: 6px;
  font-size: var(--text-label);
  font-weight: 400;
  color: var(--brand-ink);
}

.aim-config__meta {
  margin: 2px 0 0;
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: var(--text-label);
  color: var(--text-tertiary);
  white-space: nowrap;
}

.aim-config__actions {
  display: flex;
  flex: 0 0 auto;
  flex-wrap: wrap;
  gap: var(--space-1);
  justify-content: flex-end;
}

.aim-empty {
  margin: var(--space-3) 0;
  font-size: var(--text-label);
  color: var(--text-tertiary);
  text-align: center;
}
</style>
