<!--
  AI 模型设置 · /settings/ai-model（hidden 路由，入口：账本精灵输入区「管理模型」/ 头像菜单）

  三段：当前选择 / 免费模型（OpenRouter 过滤目录）/ 我的自定义模型（BYOK）。
  服务端是唯一真相源：保存选择后重拉目录；Key 只回显掩码，不落前端存储。
-->
<template>
  <div class="aim-page">
    <PageHeaderBar
      title="AI 模型"
      subtitle="选择账本精灵使用的模型；也可以接入自己的 API Key。"
    >
      <template #action>
        <el-button size="small" @click="goAgent">返回对话</el-button>
      </template>
    </PageHeaderBar>

    <div class="aim-shell">
      <el-alert
        v-if="loadError"
        type="error"
        :title="loadError"
        show-icon
        :closable="false"
      />
      <el-alert
        v-if="selectionError"
        type="warning"
        :title="selectionError"
        show-icon
        :closable="false"
      />

      <section class="aim-card">
        <SectionHeader
          title="当前模型"
          info="每轮对话按这里的选择调用模型；免费模型与自定义模型不消耗系统额度。"
        />
        <div class="aim-current">
          <div class="aim-current__main">
            <p class="aim-current__label">{{ modelLabel }}</p>
            <p class="aim-current__meta">{{ currentDescription }}</p>
          </div>
          <el-button
            v-if="selection.kind !== 'system'"
            size="small"
            :loading="saving"
            @click="applySystem"
          >
            切回系统默认
          </el-button>
        </div>
        <p v-if="catalog?.free_quota" class="aim-hint">
          今日免费模型额度已用 {{ catalog.free_quota.used }}/{{
            catalog.free_quota.quota
          }}
          次，剩余 {{ catalog.free_quota.remaining }} 次。
        </p>
      </section>

      <FreeModelPanel
        :catalog="catalog"
        :selection="selection"
        :loading="loading"
        :saving="saving"
        @use="applyFree"
      />

      <CustomConfigPanel
        :configs="catalog?.custom ?? []"
        :selection="selection"
        :saving="saving"
        :testing-id="testingId"
        @create="openCreate"
        @use="applyCustom"
        @test="testConfig"
        @edit="openEdit"
        @remove="removeConfig"
      />

      <p class="aim-footnote">
        说明：免费模型与自定义模型的质量可能低于系统默认模型；如果对话结果异常，可随时切回系统默认。
      </p>
    </div>

    <LlmConfigDialog
      v-model:visible="dialogOpen"
      :config="editingConfig"
      @saved="load"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onActivated, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage, ElMessageBox } from "element-plus";
import PageHeaderBar from "@/components/PageHeaderBar/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import { useMultiTagsStoreHook } from "@/store/modules/multiTags";
import {
  deleteLlmConfig,
  testLlmConfig,
  type AgentLlmConfig,
  type AgentModelSelection
} from "@/api/agentLlm";
import { extractLlmError, useAgentModels } from "../agent/useAgentModels";
import LlmConfigDialog from "./components/LlmConfigDialog.vue";
import FreeModelPanel from "./components/FreeModelPanel.vue";
import CustomConfigPanel from "./components/CustomConfigPanel.vue";

defineOptions({ name: "AiModelSettings" });

const route = useRoute();
const router = useRouter();
const registerTag = () => {
  useMultiTagsStoreHook().handleTags("push", {
    path: route.path,
    name: route.name as string,
    meta: {
      title: route.meta.title || "AI 模型",
      ...(route.meta as Record<string, unknown>)
    }
  });
};

const {
  catalog,
  loading,
  saving,
  loadError,
  selection,
  selectionError,
  currentLabel: modelLabel,
  load,
  select
} = useAgentModels();

const dialogOpen = ref(false);
const editingConfig = ref<AgentLlmConfig | null>(null);
const testingId = ref<number | null>(null);

const currentDescription = computed(() => {
  const sel: AgentModelSelection = selection.value;
  if (sel.kind === "system") return "使用平台默认模型，计入平台额度";
  if (sel.kind === "openrouter_free")
    return `免费模型${sel.model_id ? ` · ${sel.model_id}` : ""}`;
  const cfg = catalog.value?.custom.find(c => c.id === sel.config_id);
  return cfg
    ? `自定义 · ${cfg.model_id} · ${cfg.base_url}`
    : "自定义模型（配置可能已删除，请重新选择）";
});

function isCustomActive(id: number): boolean {
  return (
    selection.value.kind === "custom" && selection.value.config_id === id
  );
}

function isFreeActive(model: string): boolean {
  return (
    selection.value.kind === "openrouter_free" &&
    selection.value.model_id === model
  );
}

function goAgent(): void {
  void router.push("/agent");
}

async function applySystem(): Promise<void> {
  await select({ kind: "system" });
}

async function applyFree(model: string): Promise<void> {
  if (isFreeActive(model)) return;
  await select({ kind: "openrouter_free", model });
}

async function applyCustom(configId: number): Promise<void> {
  if (isCustomActive(configId)) return;
  await select({ kind: "custom", config_id: configId });
}

function openCreate(): void {
  editingConfig.value = null;
  dialogOpen.value = true;
}

function openEdit(config: AgentLlmConfig): void {
  editingConfig.value = config;
  dialogOpen.value = true;
}

async function testConfig(config: AgentLlmConfig): Promise<void> {
  if (testingId.value !== null) return;
  testingId.value = config.id;
  try {
    const res = await testLlmConfig({ config_id: config.id });
    ElMessage.success(
      res.data.ok
        ? `连接成功：${res.data.model || config.model_id}`
        : "连接失败：上游返回异常"
    );
  } catch (e) {
    ElMessage.error(extractLlmError(e, "连接测试失败，请检查配置"));
  } finally {
    testingId.value = null;
  }
}

async function removeConfig(config: AgentLlmConfig): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `确定删除自定义模型「${config.name}」吗？`,
      "删除配置",
      {
        type: "warning",
        confirmButtonText: "删除",
        cancelButtonText: "取消"
      }
    );
  } catch {
    return;
  }
  try {
    await deleteLlmConfig(config.id);
    if (isCustomActive(config.id)) {
      await select({ kind: "system" }, { silent: true });
    }
    ElMessage.success("配置已删除");
    await load();
  } catch (e) {
    ElMessage.error(extractLlmError(e, "删除失败，请稍后重试"));
  }
}

onMounted(() => {
  registerTag();
  void load();
});

onActivated(() => {
  registerTag();
  void load();
});
</script>

<style scoped lang="scss">
.aim-page {
  min-height: 100%;
  padding: var(--space-5);
  background-color: var(--bg-page);
}

.aim-shell {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
  max-width: 900px;
  margin: var(--space-5) auto 0;
}

.aim-card {
  padding: var(--space-4);
  background-color: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
}

.aim-current {
  display: flex;
  gap: var(--space-3);
  align-items: center;
  justify-content: space-between;
  padding: var(--space-2) 0;
}

.aim-current__main {
  min-width: 0;
}

.aim-current__label {
  margin: 0;
  font-size: var(--text-body);
  font-weight: 500;
  color: var(--text-primary);
}

.aim-current__meta {
  margin: 4px 0 0;
  overflow: hidden;
  font-size: var(--text-label);
  color: var(--text-tertiary);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.aim-hint {
  margin: var(--space-2) 0 0;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-tertiary);
}

.aim-footnote {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary);
}
</style>
