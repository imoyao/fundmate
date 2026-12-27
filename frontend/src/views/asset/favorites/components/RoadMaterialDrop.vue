<!--
  RoadMaterialDrop · 「增加线索」文件拖放 / 选择区（从 RoadMaterialDrawer 抽出）
  行为与视觉零变化：点选、拖入、清除已选文件，粘贴截图仍由父级抽屉统一处理。
-->
<template>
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
    <span v-if="pickedName" class="mat-drop__picked">
      已选：{{ pickedName }}
      <button
        type="button"
        class="mat-drop__clear"
        aria-label="移除已选文件"
        @click.stop="emit('clear')"
      >
        ×
      </button>
    </span>
  </div>
</template>

<script setup lang="ts">
import { ref, watch } from "vue";

defineOptions({ name: "RoadMaterialDrop" });

const props = defineProps<{
  pickedName: string;
}>();
const emit = defineEmits<{
  file: [file: File | null];
  clear: [];
}>();

const fileInputRef = ref<HTMLInputElement | null>(null);
const dragging = ref(false);

watch(
  () => props.pickedName,
  name => {
    if (!name && fileInputRef.value) fileInputRef.value.value = "";
  }
);

function triggerFile() {
  fileInputRef.value?.click();
}

function onFileChange(e: Event) {
  emit("file", (e.target as HTMLInputElement).files?.[0] || null);
}

function onDrop(e: DragEvent) {
  dragging.value = false;
  emit("file", e.dataTransfer?.files?.[0] || null);
}
</script>

<style scoped>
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
</style>
