<!--
  RoadMaterialDrawer · 增加线索（#4069 / #4083）

  一次入口，自动识别来源；「谁可以看」与「原件放在哪」都是人话选项，
  上线不展示任何评审说明或技术字段。AI 摘要只整理这条材料，不替用户写复盘。
-->
<template>
  <AppDrawer
    :model-value="modelValue"
    size="min(540px, 100vw)"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <template #header>
      <div class="mat-head">
        <h3>增加线索</h3>
        <p>把文章、文件或网页放进来，系统自动认出来源并整理摘要。</p>
        <div v-if="subjectOptions.length" class="mat-subject">
          <span>记到</span>
          <el-select
            :model-value="subjectKey"
            size="small"
            @update:model-value="emit('update:subjectKey', String($event))"
          >
            <el-option
              v-for="o in subjectOptions"
              :key="o.key"
              :label="o.label"
              :value="o.key"
            />
          </el-select>
        </div>
      </div>
    </template>

    <div class="mat-body">
      <div
        class="mat-drop"
        :class="{ 'is-over': dragging }"
        @dragover.prevent="dragging = true"
        @dragleave.prevent="dragging = false"
        @drop.prevent="onDrop"
      >
        <b>拖入文件 / 选择文件，或直接粘贴链接与文字</b>
        <span>支持 PDF · Word · Markdown · 纯文本 · 网页链接 · 截图</span>
        <input
          ref="fileInputRef"
          type="file"
          accept=".pdf,.doc,.docx,.md,.markdown,.txt,.html,.htm,image/*"
          @change="onFileChange"
        />
        <span v-if="pickedFile" class="mat-picked"
          >已选：{{ pickedFile.name }}</span
        >
      </div>

      <p class="mat-detect">
        {{ DETECT_HINT[sourceType] || DETECT_HINT.auto }}
      </p>
      <details class="mat-manual">
        <summary>识别不对？手动指定来源</summary>
        <div class="mat-pills">
          <button
            v-for="t in SOURCE_TYPES"
            :key="t"
            type="button"
            class="mat-pill"
            :class="{ 'is-active': manualType === t }"
            @click="manualType = manualType === t ? null : t"
          >
            {{ t }}
          </button>
        </div>
      </details>

      <div v-if="sourceType === 'URL 链接'" class="mat-field">
        <label for="mat-url">原文链接</label>
        <input
          id="mat-url"
          v-model.trim="url"
          type="url"
          placeholder="https://... 或公开网页链接"
        />
        <p class="mat-hint">
          填公网链接即可；若站点限制自动访问，会保留链接并请你把正文粘进来。
        </p>
      </div>

      <div v-if="needsText" class="mat-field">
        <label for="mat-text">粘贴正文</label>
        <textarea
          id="mat-text"
          v-model.trim="text"
          rows="5"
          placeholder="可以直接粘贴 Markdown、纯文本或网页正文"
        />
      </div>

      <RoadMaterialScope
        v-model:visibility="visibility"
        v-model:storage-backend="storageBackend"
        :byo-status="byoStatus"
        @connected="byoStatus = $event"
      />

      <div class="mat-field">
        <label for="mat-title">标题</label>
        <input
          id="mat-title"
          v-model.trim="title"
          type="text"
          maxlength="120"
          placeholder="会自动带出，也可以自己改"
        />
      </div>

      <div class="mat-field">
        <label> AI 摘要 <span class="mat-flag">自动生成 · 待核对</span> </label>
        <p class="mat-explain">
          保存后会提炼这份材料讲了什么、数据口径有没有写清，并标出原文位置方便你对照。摘要只是帮你读材料，<b>不会替你写复盘</b>。
        </p>
      </div>

      <div class="mat-field">
        <label for="mat-note">我的备注（选填）</label>
        <textarea
          id="mat-note"
          v-model.trim="note"
          rows="3"
          placeholder="一两句话：为什么记下这条线索、它和我哪次复盘有关"
        />
      </div>

      <p v-if="error" class="mat-error" role="alert">{{ error }}</p>
    </div>

    <template #footer>
      <div class="mat-foot">
        <el-button @click="emit('update:modelValue', false)">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submit">
          保存线索
        </el-button>
      </div>
    </template>
  </AppDrawer>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import AppDrawer from "@/components/AppDrawer/index.vue";
import RoadMaterialScope from "./RoadMaterialScope.vue";
import {
  createResearchMaterial,
  getByoStorage,
  type ByoStorageStatus
} from "@/api/research";
import {
  DETECT_HINT,
  SOURCE_TYPES,
  detectSourceType,
  validateMaterial
} from "../researchForms";

defineOptions({ name: "RoadMaterialDrawer" });

const props = defineProps<{
  modelValue: boolean;
  subjectKey: string;
  subjectName: string;
  subjectOptions: { key: string; label: string }[];
}>();
const emit = defineEmits<{
  "update:modelValue": [value: boolean];
  "update:subjectKey": [value: string];
  saved: [];
}>();

const pickedFile = ref<File | null>(null);
const fileInputRef = ref<HTMLInputElement | null>(null);
const dragging = ref(false);
const url = ref("");
const text = ref("");
const title = ref("");
const note = ref("");
const manualType = ref<string | null>(null);
const visibility = ref<"private" | "public">("private");
const storageBackend = ref<"default" | "byo">("default");
const byoStatus = ref<ByoStorageStatus | null>(null);
const error = ref("");
const saving = ref(false);

const sourceType = computed(() =>
  detectSourceType(pickedFile.value, url.value, manualType.value)
);
const needsText = computed(
  () =>
    sourceType.value === "Markdown" ||
    sourceType.value === "纯文本" ||
    sourceType.value === "URL 链接"
);

watch(
  () => props.modelValue,
  open => {
    if (!open) return;
    pickedFile.value = null;
    if (fileInputRef.value) fileInputRef.value.value = "";
    url.value = "";
    text.value = "";
    title.value = "";
    note.value = "";
    manualType.value = null;
    visibility.value = "private";
    storageBackend.value = "default";
    error.value = "";
    void getByoStorage()
      .then(res => {
        byoStatus.value = res.data;
      })
      .catch(() => {
        byoStatus.value = null;
      });
  }
);

function onFileChange(e: Event) {
  pickedFile.value = (e.target as HTMLInputElement).files?.[0] || null;
  if (pickedFile.value && !title.value) {
    title.value = pickedFile.value.name.replace(/\.[^.]+$/, "");
  }
}
function onDrop(e: DragEvent) {
  dragging.value = false;
  pickedFile.value = e.dataTransfer?.files?.[0] || null;
  if (pickedFile.value && !title.value) {
    title.value = pickedFile.value.name.replace(/\.[^.]+$/, "");
  }
}
async function submit() {
  error.value = "";
  const msg = validateMaterial({
    subjectKey: props.subjectKey,
    file: pickedFile.value,
    url: url.value,
    text: text.value,
    title: title.value,
    visibility: visibility.value,
    storageBackend: storageBackend.value,
    byoConnected: Boolean(byoStatus.value?.configured),
    sourceType: sourceType.value
  });
  if (msg) {
    error.value = msg;
    return;
  }
  const finalTitle =
    title.value || (sourceType.value === "URL 链接" ? url.value : "未命名线索");
  saving.value = true;
  try {
    await createResearchMaterial({
      subjectKey: props.subjectKey,
      title: finalTitle,
      visibility: visibility.value,
      storageBackend: storageBackend.value,
      sourceType: sourceType.value,
      url: sourceType.value === "URL 链接" ? url.value : null,
      site: sourceType.value === "URL 链接" ? new URL(url.value).host : null,
      content: text.value,
      note: note.value,
      file: pickedFile.value
    });
    emit("saved");
    emit("update:modelValue", false);
  } catch {
    error.value = "线索没能保存，请稍后再试。";
  } finally {
    saving.value = false;
  }
}
</script>

<style scoped>
.mat-head h3 {
  margin: 0 0 var(--space-1);
  font-size: var(--text-title);
  font-weight: 600;
}

.mat-subject {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  margin-top: var(--space-2);
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.mat-head p,
.mat-hint,
.mat-detect,
.mat-explain {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

.mat-body {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.mat-drop {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: var(--space-3);
  text-align: center;
  background: var(--brand-100);
  border: 1.5px dashed var(--brand-400);
  border-radius: var(--radius-sm);
}

.mat-drop.is-over {
  border-color: var(--brand-700);
}

.mat-drop b {
  font-size: var(--text-small);
  color: var(--brand-ink);
}

.mat-drop input {
  max-width: 100%;
  margin: var(--space-1) auto 0;
  font-size: var(--text-label);
}

.mat-picked {
  color: var(--text-secondary);
}

.mat-manual summary {
  font-size: var(--text-label);
  color: var(--brand-ink);
  cursor: pointer;
}

.mat-field {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.mat-field label {
  font-size: var(--text-small);
  font-weight: 600;
}

.mat-field input,
.mat-field textarea {
  width: 100%;
  padding: 8px 10px;
  font-size: var(--text-small);
  color: var(--text-primary);
  background: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-sm);
}

.mat-flag {
  margin-left: var(--space-2);
  font-size: var(--text-label);
  font-weight: 400;
  color: var(--text-tertiary-ink);
}

.mat-explain {
  padding: var(--space-2);
  background: var(--bg-soft);
  border-radius: var(--radius-sm);
}

.mat-error {
  padding: var(--space-2);
  margin: 0;
  font-size: var(--text-label);
  color: var(--brand-ink);
  background: var(--brand-100);
  border: 1px solid var(--brand-400);
  border-radius: var(--radius-sm);
}

.mat-foot {
  display: flex;
  gap: var(--space-2);
  justify-content: flex-end;
}
</style>
