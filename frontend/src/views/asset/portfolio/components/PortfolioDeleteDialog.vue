<!--
  PortfolioDeleteDialog · 删除组合确认（#3861）

  旧实现用轻量 `el-popconfirm`（一句「关联账户将自动解绑」+ 按钮「删除」），与会
  「不可逆 + 批量解绑」的后果不相称，误触即数据丢失。改为与账户删除同级对话框：
  标题即动作、正文写清对象与「解绑但持仓仍在」的确切后果、主按钮为「删除组合」。
-->
<script setup lang="ts">
defineProps<{
  visible: boolean;
  /** 要删除的组合名称（正文回显，让用户确认删的是哪一个） */
  portfolioName: string;
}>();

const emit = defineEmits<{
  "update:visible": [value: boolean];
  confirm: [];
}>();
</script>

<template>
  <el-dialog
    :model-value="visible"
    title="删除组合"
    :width="'var(--dialog-width-confirm)'"
    @update:model-value="emit('update:visible', $event)"
  >
    <p class="portfolio-delete__lead">
      确定删除组合「<strong>{{ portfolioName }}</strong
      >」吗？
    </p>
    <p class="portfolio-delete__hint">
      关联账户将自动解绑；持仓仍在，但不再归属此组合。此操作不可恢复。
    </p>
    <template #footer>
      <el-button @click="emit('update:visible', false)">取消</el-button>
      <el-button type="danger" @click="emit('confirm')">删除组合</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.portfolio-delete__lead {
  margin: 0 0 8px;
  color: var(--text-primary);
}

.portfolio-delete__hint {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--color-danger-ink);
}
</style>
