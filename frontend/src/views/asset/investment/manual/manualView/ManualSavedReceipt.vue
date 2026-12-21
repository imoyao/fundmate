<template>
  <!-- 记完一笔的内联回执：替代原先的模态二次确认。
       原流程「记账成功 → 再弹一个框问继续还是返回」是一次额外的点击，
       而答案**只影响下一屏**——把它降级成一条可忽略的横条，默认就停在
       「已重置、可继续录入」这个状态。 -->
  <div class="saved-bar" role="status">
    <IconifyIconOffline
      icon="ep:circle-check-filled"
      class="saved-icon"
      aria-hidden="true"
    />
    <span>已记账，可直接录入下一笔</span>
    <!-- #3868：原按钮名不副实——写着去持仓、实际绑定 router.back()，从盘点/直达
         链接进来会回别处。文案改为与行为一致的「返回上一页」 -->
    <el-button text size="small" @click="emit('back')">返回上一页</el-button>
    <el-button text size="small" @click="emit('dismiss')">收起</el-button>
  </div>
</template>

<script setup lang="ts">
import { IconifyIconOffline } from "@/components/ReIcon";

const emit = defineEmits<{ (e: "back"): void; (e: "dismiss"): void }>();
</script>

<style scoped>
/* 成功语义用「图标 + 文案」，底色与预览条同一档，刻意做得比预览条更轻
   （它是可以忽略的，不是需要阅读的信息）。 */
.saved-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 12px;
  align-items: center;
  padding: 8px 12px;
  font-size: var(--text-label);
  color: var(--text-secondary);
  background-color: var(--bg-soft);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
}

.saved-icon {
  color: var(--color-success-ink);
}

.saved-bar > .el-button:first-of-type {
  margin-left: auto;
}
</style>
