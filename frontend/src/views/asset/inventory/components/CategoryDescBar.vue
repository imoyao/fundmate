<template>
  <div v-if="desc" class="category-desc">
    <el-tooltip
      placement="bottom-start"
      :popper-class="tipClass"
      :trigger="['hover', 'focus']"
    >
      <span
        class="category-desc__trigger"
        tabindex="0"
        role="img"
        :aria-label="`大类说明：${desc}`"
      >
        <IconifyIconOffline icon="ep:question-filled" />
        大类说明
      </span>
      <template #content>
        <template v-if="paragraphs.length">
          <p v-for="(paragraph, i) in paragraphs" :key="i">{{ paragraph }}</p>
        </template>
        <template v-else>{{ desc }}</template>
      </template>
    </el-tooltip>
  </div>
</template>

<script setup lang="ts">
/**
 * 大类说明入口（全面盘点页内容区第一层）。
 *
 * 原实现是一张 `--bg-soft` 卡片，整段说明（投资理财那条约 60 字）常驻首屏，
 * 把「快捷操作」挤到折叠线以下。这段说明只有第一次进这个大类才要看，
 * 故收成一个「?」提示：hover / 聚焦可读，首屏让给真正要点的入口（#1736）。
 *
 * 文案载体仍按字数自动选：短句走深色气泡，长句升格成浅色说明卡并按句分行
 * （判据在 utils/tooltipText.ts，与 SectionHeader 同一套）。
 */
import { computed } from "vue";
import { IconifyIconOffline } from "@/components/ReIcon";
import { tipPopperClass, tipParagraphs } from "@/utils/tooltipText";

const props = defineProps<{
  /** 当前大类的说明文案；空串时整块不渲染 */
  desc: string;
}>();

const paragraphs = computed(() => tipParagraphs(props.desc));
const tipClass = computed(() => tipPopperClass(props.desc));
</script>

<style scoped>
/* 由宿主 `.inventory-tabs-block` 的 gap 控制间距（说明是标签栏的附注，不是新的一块） */
.category-desc {
  display: flex;
}

.category-desc__trigger {
  display: inline-flex;
  gap: 4px;
  align-items: center;
  padding: 2px 4px;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
  cursor: help;
  border-radius: var(--radius-sm);
}

.category-desc__trigger:hover {
  color: var(--text-secondary);
}

.category-desc__trigger:focus-visible {
  outline: none;
  box-shadow: var(--focus-ring);
}
</style>
