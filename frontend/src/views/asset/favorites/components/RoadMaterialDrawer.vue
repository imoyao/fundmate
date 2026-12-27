<!--
  RoadMaterialDrawer · 增加线索（#4069 / #4083）

  对齐原型 `docs/design/road-not-taken-research-archive-prototype.html` 与 design.md：
  - 记到标签钉死不换行，搜索选择器列出标的与类型；
  - 一次入口，文件 / 网页链接 / 粘贴正文三种输入都直接可见；
  - 自动识别来源 + 手动指定胶囊；可选从 IMA 目标库导入资料；
  - 「谁可以看」「原件放在哪」人话两态；AI 摘要只整理材料，不替用户写复盘。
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
        <RoadSubjectSelect
          v-if="subjectOptions.length"
          :model-value="subjectKey"
          :options="subjectOptions"
          @update:model-value="emit('update:subjectKey', $event)"
        />
      </div>
    </template>

    <div class="mat-body" @paste="onPaste">
      <!-- 一次入口：文件 / 链接 / 正文三个通路都直接可见 -->
      <div
        class="mat-drop"
        :class="{ 'is-over': dragging }"
        tabindex="0"
        role="button"
        aria-label="拖入文件，或点此选择文件，也可以直接粘贴链接、文字或截图"
        @dragover.prevent="dragging = true"
        @dragleave.prevent="dragging = false"
        @drop.prevent="onDrop"
        @click="triggerFile"
        @keydown.enter.prevent="triggerFile"
      >
        <b>拖入文件 / 选择文件，或直接粘贴链接与文字</b>
        <span>支持 PDF · Word · Markdown · 纯文本 · 网页链接 · 截图</span>
        <button type="button" class="mat-drop__btn" @click.stop="triggerFile">
          选择文件
        </button>
        <input
          ref="fileInputRef"
          class="mat-drop__input"
          type="file"
          accept=".pdf,.doc,.docx,.md,.markdown,.txt,.html,.htm,image/*"
          @change="onFileChange"
        />
        <span v-if="pickedFile" class="mat-drop__picked">
          已选：{{ pickedFile.name }}
          <button
            type="button"
            class="mat-drop__clear"
            aria-label="移除已选文件"
            @click.stop="clearFile"
          >
            ×
          </button>
        </span>
      </div>

      <div class="mat-field">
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

      <div class="mat-field">
        <label for="mat-text">粘贴正文</label>
        <textarea
          id="mat-text"
          v-model.trim="text"
          rows="5"
          placeholder="可以直接粘贴 Markdown、纯文本或网页正文"
        />
      </div>

      <p class="mat-detect">
        {{ DETECT_HINT[sourceType] || DETECT_HINT.auto }}
      </p>
      <details class="mat-manual">
        <summary>识别不对？手动指定来源</summary>
        <div class="mat-pills" role="group" aria-label="手动指定来源">
          <button
            v-for="t in SOURCE_TYPES"
            :key="t"
            type="button"
            class="mat-pill"
            :class="{ 'is-active': manualType === t }"
            :aria-pressed="manualType === t"
            @click="manualType = manualType === t ? null : t"
          >
            {{ t }}
          </button>
        </div>
      </details>

      <RoadImaPicker
        :open="modelValue"
        :subject-key="subjectKey"
        :visibility="visibility"
        :storage-backend="storageBackend"
        @imported="onImaImported"
      />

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
        <button
          type="button"
          class="mat-btn"
          @click="emit('update:modelValue', false)"
        >
          取消
        </button>
        <button
          type="button"
          class="mat-btn mat-btn--primary"
          :disabled="saving"
          @click="submit"
        >
          {{ saving ? "保存中…" : "保存线索" }}
        </button>
      </div>
    </template>
  </AppDrawer>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import AppDrawer from "@/components/AppDrawer/index.vue";
import RoadSubjectSelect, { type SubjectOption } from "./RoadSubjectSelect.vue";
import RoadImaPicker from "./RoadImaPicker.vue";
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
  subjectOptions: SubjectOption[];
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
/** 无文件、无链接、只粘了正文时，识别为纯文本（或手动指定的类型） */
const effectiveSourceType = computed(() =>
  sourceType.value === "auto" && text.value.trim()
    ? manualType.value || "纯文本"
    : sourceType.value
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

function triggerFile() {
  fileInputRef.value?.click();
}

function clearFile() {
  pickedFile.value = null;
  if (fileInputRef.value) fileInputRef.value.value = "";
}

function acceptFile(file: File | null) {
  if (!file) return;
  pickedFile.value = file;
  if (!title.value) title.value = file.name.replace(/\.[^.]+$/, "");
}

function onFileChange(e: Event) {
  acceptFile((e.target as HTMLInputElement).files?.[0] || null);
}

function onDrop(e: DragEvent) {
  dragging.value = false;
  acceptFile(e.dataTransfer?.files?.[0] || null);
}

/** 粘贴：图片→截图文件；文本→自动分辨链接与正文；输入框内交给各自 v-model */
function onPaste(e: ClipboardEvent) {
  const target = e.target as HTMLElement | null;
  if (target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA")) {
    return;
  }
  const items = e.clipboardData?.items;
  if (items) {
    for (const item of Array.from(items)) {
      if (item.kind === "file" && item.type.startsWith("image/")) {
        const file = item.getAsFile();
        if (file) {
          e.preventDefault();
          acceptFile(
            new File([file], `截图-${Date.now()}.png`, { type: file.type })
          );
          return;
        }
      }
    }
  }
  const plain = e.clipboardData?.getData("text/plain")?.trim();
  if (!plain) return;
  e.preventDefault();
  if (/^https?:\/\/\S+$/i.test(plain)) {
    url.value = plain;
    if (!title.value) title.value = "";
  } else {
    text.value = text.value ? `${text.value}\n${plain}` : plain;
  }
}

function onImaImported(name: string) {
  emit("saved");
  emit("update:modelValue", false);
  void name;
}

async function submit() {
  error.value = "";
  const type = effectiveSourceType.value;
  const msg = validateMaterial({
    subjectKey: props.subjectKey,
    file: pickedFile.value,
    url: url.value,
    text: text.value,
    title: title.value,
    visibility: visibility.value,
    storageBackend: storageBackend.value,
    byoConnected: Boolean(byoStatus.value?.configured),
    sourceType: type
  });
  if (msg) {
    error.value = msg;
    return;
  }
  const finalTitle =
    title.value ||
    (type === "URL 链接" && url.value ? url.value : "未命名线索");
  saving.value = true;
  try {
    await createResearchMaterial({
      subjectKey: props.subjectKey,
      title: finalTitle,
      visibility: visibility.value,
      storageBackend: storageBackend.value,
      sourceType: type,
      url: type === "URL 链接" ? url.value : null,
      site: type === "URL 链接" && url.value ? new URL(url.value).host : null,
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

.mat-head p,
.mat-hint,
.mat-detect,
.mat-explain {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

.mat-head .subject-select {
  margin-top: var(--space-2);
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
  align-items: center;
  padding: var(--space-4, 16px) var(--space-3);
  text-align: center;
  cursor: pointer;
  background: var(--brand-100);
  border: 1.5px dashed var(--brand-400);
  border-radius: var(--radius-sm);
  transition:
    border-color 0.15s ease,
    background-color 0.15s ease;
}

.mat-drop:hover,
.mat-drop.is-over,
.mat-drop:focus-visible {
  background: var(--brand-100);
  border-color: var(--brand-700);
}

.mat-drop b {
  font-size: var(--text-small);
  color: var(--brand-ink);
}

.mat-drop span {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.mat-drop__btn {
  min-height: 32px;
  padding: 0 14px;
  margin-top: var(--space-1);
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--brand-ink);
  white-space: nowrap;
  background: var(--bg-card);
  border: 1px solid var(--brand-400);
  border-radius: var(--radius-pill);
}

.mat-drop__btn:hover {
  background: var(--brand-100);
}

.mat-drop__input {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  white-space: nowrap;
  border: 0;
  clip: rect(0, 0, 0, 0);
}

.mat-drop__picked {
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
  max-width: 100%;
  padding: 2px 10px;
  overflow: hidden;
  text-overflow: ellipsis;
  color: var(--text-secondary) !important;
  white-space: nowrap;
  background: var(--bg-card);
  border-radius: var(--radius-pill);
}

.mat-drop__clear {
  padding: 0 2px;
  font-size: var(--text-body);
  line-height: 1;
  color: var(--text-tertiary-ink);
  background: transparent;
  border: 0;
}

.mat-detect {
  padding: var(--space-2) var(--space-3);
  color: var(--brand-ink);
  background: var(--brand-100);
  border-radius: var(--radius-sm);
}

.mat-manual {
  padding: 6px 12px;
  background: var(--bg-subtle);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-sm);
}

.mat-manual summary {
  display: flex;
  align-items: center;
  min-height: 30px;
  font-size: var(--text-label);
  color: var(--text-secondary);
  cursor: pointer;
}

.mat-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding-top: 6px;
}

.mat-pill {
  min-height: 30px;
  padding: 0 12px;
  font-size: var(--text-label);
  color: var(--text-secondary);
  white-space: nowrap;
  background: var(--bg-card);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-pill);
  transition:
    background-color 0.15s ease,
    border-color 0.15s ease,
    color 0.15s ease;
}

.mat-pill:hover {
  border-color: var(--brand-400);
}

.mat-pill.is-active {
  font-weight: 600;
  color: var(--brand-ink);
  background: var(--brand-100);
  border-color: var(--brand-400);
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
  min-height: 40px;
  padding: 8px 11px;
  font-size: var(--text-small);
  line-height: 1.7;
  color: var(--text-primary);
  background: var(--bg-card);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
}

.mat-field textarea {
  resize: vertical;
}

.mat-flag {
  padding: 1px 8px;
  margin-left: var(--space-2);
  font-size: var(--text-label);
  font-weight: 400;
  color: var(--text-tertiary-ink);
  background: var(--bg-soft);
  border-radius: var(--radius-pill);
}

.mat-explain {
  padding: var(--space-2) var(--space-3);
  background: var(--bg-subtle);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-sm);
}

.mat-error {
  padding: var(--space-2) var(--space-3);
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

.mat-btn {
  min-height: 40px;
  padding: 0 20px;
  font-size: var(--text-small);
  font-weight: 600;
  color: var(--text-primary);
  white-space: nowrap;
  background: var(--bg-card);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-pill);
}

.mat-btn:hover {
  border-color: var(--brand-400);
}

.mat-btn--primary {
  color: var(--text-inverse, #fff);
  background: var(--brand-solid, var(--brand-800));
  border-color: var(--brand-solid, var(--brand-800));
}

.mat-btn--primary:hover {
  background: var(--brand-900, var(--brand-800));
  border-color: var(--brand-900, var(--brand-800));
}

.mat-btn:disabled {
  cursor: not-allowed;
  opacity: 0.5;
}
</style>
