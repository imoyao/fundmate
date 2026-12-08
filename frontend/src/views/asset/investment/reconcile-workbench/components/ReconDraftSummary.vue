<template>
  <!--
    待入库草稿（2026-12-08 收窄为一个提示条）。

    对账中心不再提供「确认入库」：候选面板是**只读表**（零个输入控件、10 列合计
    1140px 塞进 720px 浮层必然横滚），而「确认入库」这个动作一旦留在对账中心，
    「弱核对 + 直接入库」的捷径就还在——重复问题只是换个位置。现在唯一的核对与
    入库入口是导入向导 Step 2（可编辑单元格 / 批修 / 基金匹配 / 勾选）。
  -->
  <section v-if="count > 0" class="recon-draft-note" role="status">
    <span class="recon-draft-note__text">有 {{ count }} 条待入库草稿</span>
    <button
      type="button"
      class="recon-draft-note__link"
      @click="emit('goImport')"
    >
      去导入页核对
    </button>
  </section>
</template>

<script setup lang="ts">
defineOptions({ name: "ReconDraftSummary" });

defineProps<{
  /** 待入库候选条数 */
  count: number;
}>();

const emit = defineEmits<{
  /** 跳导入向导（唯一的核对与入库入口） */
  goImport: [];
}>();
</script>

<style scoped>
.recon-draft-note {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  padding: 10px 16px;
  margin-bottom: var(--space-standard);
  background: color-mix(in srgb, var(--brand-100) 35%, var(--bg-card));
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
}

.recon-draft-note__text {
  font-family: var(--font-ui);
  font-size: var(--text-label);
  color: var(--text-primary);
}

.recon-draft-note__link {
  padding: 0;
  font-family: var(--font-ui);
  font-size: var(--text-label);
  color: var(--brand-ink);
  cursor: pointer;
  background: transparent;
  border: none;
  border-bottom: 1px dashed currentcolor;
}

.recon-draft-note__link:hover {
  color: var(--brand-solid);
}
</style>
