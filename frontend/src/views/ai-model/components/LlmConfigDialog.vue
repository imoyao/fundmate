<!--
  自定义模型配置弹窗：OpenAI 兼容厂商 + 模型 ID + 用户自己的 API Key。
  支持探查厂商 /models 与最小对话测试；Key 只在提交时上传，编辑留空表示不改。
-->
<template>
  <el-dialog
    v-model="visible"
    :title="isEdit ? '编辑自定义模型' : '新增自定义模型'"
    :width="'var(--dialog-width-form)'"
    destroy-on-close
  >
    <el-form label-position="top" @submit.prevent>
      <el-form-item label="配置名称" required>
        <el-input
          v-model="form.name"
          maxlength="40"
          placeholder="例如：我的 DeepSeek"
        />
      </el-form-item>

      <el-form-item label="厂商 Base URL" required>
        <el-input
          v-model="form.base_url"
          placeholder="https://api.deepseek.com/v1"
        />
        <p class="llm-dialog__hint">
          仅支持 https 的 OpenAI 兼容接口根地址（会附带 /chat/completions）。
        </p>
      </el-form-item>

      <el-form-item label="模型 ID" required>
        <div class="llm-dialog__model-row">
          <el-select
            v-if="probeModels.length > 0"
            v-model="form.model_id"
            class="llm-dialog__model-control"
            filterable
            allow-create
            default-first-option
            placeholder="从探查结果选择或输入模型 ID"
          >
            <el-option
              v-for="m in probeModels"
              :key="m"
              :label="m"
              :value="m"
            />
          </el-select>
          <el-input
            v-else
            v-model="form.model_id"
            class="llm-dialog__model-control"
            placeholder="例如：deepseek-chat"
          />
          <el-button :loading="probing" @click="onProbe">
            {{ probeModels.length > 0 ? "重新探查" : "探查可用模型" }}
          </el-button>
        </div>
        <p v-if="probeHint" class="llm-dialog__hint">{{ probeHint }}</p>
      </el-form-item>

      <el-form-item
        :label="isEdit ? 'API Key（留空表示不修改）' : 'API Key'"
        :required="!isEdit"
      >
        <el-input
          v-model="form.api_key"
          type="password"
          show-password
          autocomplete="off"
          :placeholder="
            isEdit
              ? `当前已保存：${config?.api_key_masked || '********'}`
              : 'sk-...'
          "
        />
        <p class="llm-dialog__hint">
          Key 加密保存，只回显末 4 位；切换模型后若上游失败，不会自动回落到系统
          Key。
        </p>
      </el-form-item>

      <el-form-item>
        <el-checkbox v-model="form.supports_response_format">
          上游支持 response_format（用于结构化输出，不确定可不勾）
        </el-checkbox>
      </el-form-item>

      <p v-if="testMessage" class="llm-dialog__test" role="status">
        {{ testMessage }}
      </p>
    </el-form>

    <template #footer>
      <div class="llm-dialog__footer">
        <el-button :loading="testing" @click="onTest">测试连接</el-button>
        <span class="llm-dialog__spacer" />
        <el-button @click="visible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="onSave">
          保存
        </el-button>
      </div>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import {
  createLlmConfig,
  probeLlmModels,
  testLlmConfig,
  updateLlmConfig,
  type AgentLlmConfig,
  type LlmConfigUpdatePayload
} from "@/api/agentLlm";
import { extractLlmError } from "../../agent/useAgentModels";

defineOptions({ name: "LlmConfigDialog" });

const visible = defineModel<boolean>("visible", { required: true });
const props = defineProps<{ config: AgentLlmConfig | null }>();
const emit = defineEmits<{ (e: "saved"): void }>();

const isEdit = computed(() => props.config !== null);

const form = reactive({
  name: "",
  base_url: "",
  model_id: "",
  api_key: "",
  supports_response_format: false
});

const probing = ref(false);
const testing = ref(false);
const saving = ref(false);
const probeModels = ref<string[]>([]);
const probeHint = ref("");
const testMessage = ref("");

function resetForm(): void {
  const cfg = props.config;
  form.name = cfg?.name ?? "";
  form.base_url = cfg?.base_url ?? "";
  form.model_id = cfg?.model_id ?? "";
  form.api_key = "";
  form.supports_response_format = cfg?.supports_response_format ?? false;
  probeModels.value = [];
  probeHint.value = "";
  testMessage.value = "";
}

watch(
  () => [visible.value, props.config] as const,
  ([open]) => {
    if (open) resetForm();
  }
);

function validateTarget(requireKey: boolean): boolean {
  if (!form.base_url.trim()) {
    ElMessage.warning("请填写厂商 Base URL");
    return false;
  }
  if (!form.model_id.trim()) {
    ElMessage.warning("请填写模型 ID");
    return false;
  }
  if (requireKey && !form.api_key.trim() && !isEdit.value) {
    ElMessage.warning("请填写 API Key");
    return false;
  }
  return true;
}

async function onProbe(): Promise<void> {
  const base = form.base_url.trim();
  const key = form.api_key.trim();
  if (!base) {
    ElMessage.warning("请先填写厂商 Base URL");
    return;
  }
  if (!key && !isEdit.value) {
    ElMessage.warning("探查模型需要填写 API Key");
    return;
  }
  probing.value = true;
  probeHint.value = "";
  try {
    const res = await probeLlmModels({
      base_url: base,
      api_key: key || undefined,
      config_id: isEdit.value ? props.config?.id : undefined
    });
    probeModels.value = res.data.models;
    const count = res.data.count;
    probeHint.value =
      count > 0
        ? `探查到 ${count} 个模型，可在上方选择`
        : "厂商没有返回可用模型，请手动填写模型 ID";
  } catch (e) {
    probeHint.value = extractLlmError(e, "探查失败，请检查地址与 Key");
  } finally {
    probing.value = false;
  }
}

async function onTest(): Promise<void> {
  if (!validateTarget(false)) return;
  testing.value = true;
  testMessage.value = "";
  try {
    const res = await testLlmConfig({
      base_url: form.base_url.trim(),
      model_id: form.model_id.trim(),
      api_key: form.api_key.trim() || undefined,
      config_id: isEdit.value ? props.config?.id : undefined
    });
    testMessage.value = res.data.ok
      ? `连接成功：${res.data.model || form.model_id}`
      : "连接失败：上游返回异常";
    if (res.data.ok) ElMessage.success("连接测试通过");
  } catch (e) {
    const msg = extractLlmError(e, "连接测试失败，请检查地址、模型与 Key");
    testMessage.value = msg;
    ElMessage.error(msg);
  } finally {
    testing.value = false;
  }
}

async function onSave(): Promise<void> {
  if (!validateTarget(true)) return;
  if (!form.name.trim()) {
    ElMessage.warning("请填写配置名称");
    return;
  }
  saving.value = true;
  try {
    if (props.config) {
      const payload: LlmConfigUpdatePayload = {
        name: form.name.trim(),
        base_url: form.base_url.trim(),
        model_id: form.model_id.trim(),
        supports_response_format: form.supports_response_format
      };
      if (form.api_key.trim()) payload.api_key = form.api_key.trim();
      await updateLlmConfig(props.config.id, payload);
      ElMessage.success("配置已更新");
    } else {
      await createLlmConfig({
        name: form.name.trim(),
        base_url: form.base_url.trim(),
        model_id: form.model_id.trim(),
        api_key: form.api_key.trim(),
        supports_response_format: form.supports_response_format
      });
      ElMessage.success("配置已添加");
    }
    visible.value = false;
    emit("saved");
  } catch (e) {
    ElMessage.error(extractLlmError(e, "保存失败，请检查填写内容"));
  } finally {
    saving.value = false;
  }
}
</script>

<style scoped lang="scss">
.llm-dialog__hint {
  width: 100%;
  margin: 4px 0 0;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-tertiary);
}

.llm-dialog__model-row {
  display: flex;
  gap: var(--space-2);
  width: 100%;
}

.llm-dialog__model-control {
  flex: 1;
  min-width: 0;
}

.llm-dialog__test {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.llm-dialog__footer {
  display: flex;
  gap: var(--space-2);
  align-items: center;
}

.llm-dialog__spacer {
  flex: 1;
}
</style>
