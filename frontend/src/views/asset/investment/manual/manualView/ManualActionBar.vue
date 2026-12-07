<script setup lang="ts">
/**
 * 模块四：底部操作区（#980 拆分）。
 *
 * 转换不走这里：它的提交发生在步骤条第 3 步（确认转换），且第 4 步是结果页——
 * 全局按钮在那里没有可提交的对象，所以整条由父页 `v-if` 隐藏，不在本组件内判断。
 */
defineProps<{ submitting: boolean }>();

const emit = defineEmits<{
  (e: "cancel"): void;
  (e: "submit"): void;
}>();
</script>

<template>
  <div class="manual-action-bar">
    <el-button class="action-btn" @click="emit('cancel')">取消</el-button>
    <el-button
      class="action-btn"
      type="primary"
      :loading="submitting"
      @click="emit('submit')"
    >
      确认记账
    </el-button>
  </div>
</template>

<style scoped>
/**
 * 提交条固定在卡片底部（`sticky bottom-0`）。
 *
 * 为什么吸底：卖出 / 兑付表单有 5~6 个字段，加上顶部待办卡，375px 屏上「确认记账」
 * 一开始就在视口外；用户填完还得先滚一段才能交，而表单内部的提示（折算单价、
 * 影响预览）恰恰在这一屏。吸底让「填」与「交」同屏。
 *
 * 底色用 --bg-card 而不是半透明 + 毛玻璃：滚动内容从下方穿过，需要的是**遮住**，
 * 高斯模糊会让下面的数字变成一团可辨认但读不清的噪点（design.md 毛玻璃只给
 * 蒙层/浮起内容用，不给滚动的正文）。
 */
.manual-action-bar {
  position: sticky;
  bottom: 0;
  display: flex;
  gap: 12px;
  justify-content: flex-end;
  padding: 12px 0 4px;
  background-color: var(--bg-card);
  border-top: 1px solid var(--border-default);
}

/* 两个按钮同高：页面级只把主按钮压到 40px（index.vue 的 :deep），取消仍是 EP
   默认 32px —— 同一行两条基线，视觉上「取消」像是浮在下面。这里统一。 */
.action-btn {
  height: 40px;
  transition:
    transform 0.15s cubic-bezier(0.34, 1.56, 0.64, 1),
    box-shadow 0.15s;
}

.action-btn:active {
  box-shadow: none !important;
  transform: translateY(1px) scale(0.96);
}
</style>
