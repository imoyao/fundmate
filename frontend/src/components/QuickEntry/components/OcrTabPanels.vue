<!--
  导入方式面板（#980 拆分后续）：把「上传图片 / 粘贴文本」的互斥切换收在一处。

  为什么单独成组件：
  1. 两个面板形态差异大（拖拽卡 vs 输入框），切换突兀的根因是「外壳跟着内容一起换」。
     这里给两者同一个 .ocr-tab-panel 外壳与同一高度，切换只换内容；
  2. 150ms 淡入 + 轻微上移，让新内容有来处；只做 enter 不做 leave，
     总时长 150ms，不拖慢操作。尊重 prefers-reduced-motion；
  3. out-in 模式下新面板在淡入结束才挂载完成，自动聚焦必须放到 @after-enter，
     不能留在父组件的 nextTick（那时旧面板还在，focus 落空）。
-->
<template>
  <Transition name="ocr-tab" mode="out-in" @after-enter="onEntered">
    <div v-if="activeTab === 'image'" key="image" class="ocr-tab-panel">
      <ImageUploader
        :model-value="imageFile"
        tip="支持券商 / 基金 App 等持仓截图，文件不超过 5MB"
        @update:model-value="emit('update:imageFile', $event)"
      />
    </div>
    <div v-else key="text" class="ocr-tab-panel">
      <OcrTextPanel
        ref="textPanelRef"
        :model-value="textContent"
        :error="textError"
        @update:model-value="emit('update:textContent', $event)"
        @edited="emit('edited')"
      />
    </div>
  </Transition>
</template>

<script setup lang="ts">
import { nextTick, ref } from "vue";
import ImageUploader from "@/components/ImageUploader/index.vue";
import OcrTextPanel from "./OcrTextPanel.vue";

const props = defineProps<{
  activeTab: "image" | "text";
  imageFile: File | null;
  textContent: string;
  textError: string;
}>();

const emit = defineEmits<{
  "update:imageFile": [value: File | null];
  "update:textContent": [value: string];
  edited: [];
}>();

const textPanelRef = ref<InstanceType<typeof OcrTextPanel> | null>(null);

/** 淡入结束后再聚焦：out-in 模式下新面板此时才挂载完成，过早聚焦会落空 */
function onEntered(): void {
  if (props.activeTab === "text") {
    void nextTick(() => textPanelRef.value?.focus());
  }
}

defineExpose({ focusTextarea: onEntered });
</script>

<style scoped lang="scss">
/* 两个面板共用同一外壳高度：切换只换内容，不跳高度 */
.ocr-tab-panel {
  min-height: 240px;
}

/* 只做 enter：旧内容瞬时退场，新内容 150ms 淡入 + 4px 上移（design.md Motion 表） */
.ocr-tab-enter-active {
  transition:
    opacity 150ms ease,
    transform 150ms ease;
}

.ocr-tab-enter-from {
  opacity: 0;
  transform: translateY(4px);
}

@media (prefers-reduced-motion: reduce) {
  .ocr-tab-enter-active {
    transition: none;
  }
}
</style>
