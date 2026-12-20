<!--
  行内删除确认条（消息中心 /notifications）。
  设计口径：
  - 贴在原行下方展开，不弹窗、手机可用；
  - 删消息不默认删规则：勾选框默认不勾，勾了才出现关闭规则的按钮文案与持仓提示；
  - 待办不渲染删除入口（后端同样 422）。
-->
<template>
  <div class="notice-confirm" @click.stop>
    <p class="notice-confirm__question">{{ question }}</p>
    <div v-if="rule" class="notice-confirm__rule">
      <p class="notice-confirm__source">这条消息来自：{{ rule.label }}</p>
      <el-checkbox
        v-if="rule.can_stop"
        :model-value="checked"
        @change="value => emit('update:checked', Boolean(value))"
      >
        {{ rule.stop_label }}
      </el-checkbox>
      <p v-else class="notice-confirm__off">该提醒规则已关闭</p>
      <div v-if="showHeldWarning" class="notice-confirm__held" role="alert">
        <span>你还持有该产品，建议继续关注</span>
        <button
          type="button"
          class="notice-confirm__link"
          @click="emit('update:checked', false)"
        >
          保留提醒
        </button>
      </div>
    </div>
    <div class="notice-confirm__actions">
      <button
        type="button"
        class="notice-confirm__btn"
        :disabled="busy"
        @click="emit('cancel')"
      >
        取消
      </button>
      <button
        type="button"
        class="notice-confirm__btn is-primary"
        :disabled="busy"
        @click="emit('confirm')"
      >
        {{ primaryLabel }}
      </button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import type { ListItem } from "@/utils/notificationDisplay";

const props = defineProps<{
  item: ListItem;
  checked: boolean;
  busy?: boolean;
}>();

const emit = defineEmits<{
  (e: "update:checked", value: boolean): void;
  (e: "cancel"): void;
  (e: "confirm"): void;
}>();

const rule = computed(() => props.item.context?.rule ?? null);
const canStop = computed(() => Boolean(rule.value?.can_stop));
const showHeldWarning = computed(
  () => props.checked && canStop.value && Boolean(props.item.context?.is_held)
);
const question = computed(() =>
  props.item.collapseCount > 1
    ? `删除这条消息？同组已折叠的 ${props.item.collapseCount} 条原始记录会一并删除。`
    : "删除这条消息？"
);
const primaryLabel = computed(() => {
  if (!props.checked || !canStop.value) return "删除消息";
  return props.item.context?.is_held ? "仍要关闭并删除" : "删除并关闭提醒";
});
</script>

<style lang="scss" scoped>
.notice-confirm {
  display: flex;
  flex-direction: column;
  grid-column: 1 / -1;
  gap: var(--space-2);
  padding: var(--space-3);
  margin-top: var(--space-2);
  cursor: default;
  background: var(--bg-page);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-sm);
}

.notice-confirm__question {
  margin: 0;
  font-size: var(--text-body);
  font-weight: 500;
  line-height: 1.5;
  color: var(--text-primary);
}

.notice-confirm__rule {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  align-items: flex-start;
}

.notice-confirm__source {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-secondary);
}

.notice-confirm__off {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.notice-confirm__held {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  padding: var(--space-2) var(--space-3);
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--color-warning);
  background: var(--bg-soft);
  border-radius: var(--radius-sm);
}

.notice-confirm__link {
  padding: 0;
  font-size: var(--text-label);
  color: var(--brand-ink);
  text-decoration: underline;
  cursor: pointer;
  background: none;
  border: none;
}

.notice-confirm__actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  justify-content: flex-end;
}

.notice-confirm__btn {
  min-height: 32px;
  padding: 0 var(--space-3);
  font-size: var(--text-label);
  color: var(--text-secondary);
  cursor: pointer;
  background: var(--bg-page);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
}

.notice-confirm__btn.is-primary {
  color: var(--color-danger-ink);
  border-color: var(--color-danger);
}

.notice-confirm__btn.is-primary:hover {
  background: var(--color-danger-10);
}

.notice-confirm__btn:focus-visible,
.notice-confirm__link:focus-visible {
  outline: none;
  box-shadow: var(--focus-ring);
}

.notice-confirm__btn:disabled {
  cursor: not-allowed;
  opacity: 0.6;
}
</style>
