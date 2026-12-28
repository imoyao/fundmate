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
      <RoadMaterialDrop
        :picked-name="pickedFile?.name || ''"
        @file="acceptFile"
        @clear="clearFile"
      />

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
          :disabled="saving || saved"
          @click="submit"
        >
          {{
            saving
              ? summarizing
                ? "整理摘要中…"
                : "保存中…"
              : saved
                ? "已保存"
                : "保存线索"
          }}
        </button>
      </div>
    </template>
  </AppDrawer>
</template>

<script setup lang="ts">
import AppDrawer from "@/components/AppDrawer/index.vue";
import RoadSubjectSelect, { type SubjectOption } from "./RoadSubjectSelect.vue";
import RoadImaPicker from "./RoadImaPicker.vue";
import RoadMaterialDrop from "./RoadMaterialDrop.vue";
import RoadMaterialScope from "./RoadMaterialScope.vue";
import { DETECT_HINT, SOURCE_TYPES } from "../researchForms";
import { useRoadMaterialForm } from "../composables/useRoadMaterialForm";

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

const {
  pickedFile,
  url,
  text,
  title,
  note,
  manualType,
  visibility,
  storageBackend,
  byoStatus,
  error,
  saving,
  summarizing,
  saved,
  sourceType,
  acceptFile,
  clearFile,
  onPaste,
  onImaImported,
  submit
} = useRoadMaterialForm({
  isOpen: () => props.modelValue,
  subjectKey: () => props.subjectKey,
  onSaved: () => emit("saved"),
  onClose: () => emit("update:modelValue", false)
});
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
  border-radius: var(--radius-button);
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
