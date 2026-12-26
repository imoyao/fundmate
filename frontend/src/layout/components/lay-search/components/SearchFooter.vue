<script setup lang="ts">
import { useNav } from "@/layout/hooks/useNav";
import EnterOutlined from "@/assets/svg/enter_outlined.svg?component";

withDefaults(defineProps<{ total?: number }>(), {
  total: 0
});

const { device } = useNav();
</script>

<template>
  <div class="search-footer">
    <div class="search-footer-keys">
      <span class="search-footer-item">
        <kbd class="search-kbd"><EnterOutlined class="kbd-icon" /></kbd>
        <span>打开</span>
      </span>
      <span class="search-footer-item">
        <kbd class="search-kbd">↑↓</kbd>
        <span>切换</span>
      </span>
      <span class="search-footer-item">
        <kbd class="search-kbd">Esc</kbd>
        <span>关闭</span>
      </span>
    </div>
    <span v-if="device !== 'mobile' && total > 0" class="search-footer-total">
      共 {{ total }} 项
    </span>
  </div>
</template>

<style lang="scss" scoped>
.search-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.search-footer-keys {
  display: flex;
  gap: var(--space-4);
  align-items: center;
}

.search-footer-item {
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
}

.search-kbd {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 20px;
  height: 20px;
  padding: 0 5px;
  font-family: var(--font-ui);
  font-size: var(--text-label);
  line-height: 1;
  color: var(--text-secondary);
  background-color: var(--bg-soft);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-xs);
}

.kbd-icon {
  font-size: var(--text-small);
}

.search-footer-total {
  font-variant-numeric: tabular-nums;
}
</style>
