<script setup lang="ts">
import { computed } from "vue";
import type { WatchlistItem } from "@/api/watchlist";

defineOptions({ name: "WatchlistRemoveDialog" });

const props = defineProps<{
  modelValue: boolean;
  removingItem: WatchlistItem | null;
  removeScope: "current" | "all";
  currentIsCustom: boolean;
}>();

const emit = defineEmits<{
  (e: "update:modelValue", value: boolean): void;
  (e: "update:removeScope", value: "current" | "all"): void;
  (e: "confirm"): void;
}>();

const dialogVisible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit("update:modelValue", value)
});

const scope = computed({
  get: () => props.removeScope,
  set: (value: "current" | "all") => emit("update:removeScope", value)
});

const itemName = computed(
  () => props.removingItem?.display_name || props.removingItem?.symbol || ""
);

/**
 * 确认按钮文案（#3861）：随所选范围动态，把「到底删什么」写进按钮本身，
 * 不用泛化的「确定」。#3855 解耦后删除自选记录不动持仓，持仓标的同样可彻底移除自选。
 */
const confirmText = computed(() =>
  props.removeScope === "all" ? "移除并彻底删除" : "从当前分组移除"
);
</script>

<template>
  <el-dialog
    v-model="dialogVisible"
    title="移除自选"
    :width="'var(--dialog-width-confirm)'"
  >
    <p>
      确定要移除
      <strong>{{ itemName }}</strong>
      吗？
    </p>
    <div
      v-if="
        removingItem &&
        removingItem.group_ids &&
        removingItem.group_ids.length > 0
      "
      class="mt-4"
    >
      <el-radio-group v-model="scope">
        <el-radio value="all">从所有分组移除并删除</el-radio>
        <el-radio value="current" :disabled="!currentIsCustom"
          >仅从当前分组移除</el-radio
        >
      </el-radio-group>
    </div>
    <!-- 「从所有分组移除并删除」的二次确认警示：破坏性后果必须在点「确定」前可见。
         范围单选被隐藏（该自选不属于任何自定义分组）时 scope 恒为 all，同样要提示。
         #3855 解耦后删除自选记录不动持仓，标签与备注仍挂在自选记录上。 -->
    <p v-if="scope === 'all'" class="remove-scope-warn">
      将从所有分组移除并<b>彻底删除</b>该自选记录（含标签与备注，不可恢复；持仓不受影响）
    </p>
    <template #footer>
      <el-button size="large" @click="dialogVisible = false">取消</el-button>
      <el-button size="large" type="danger" @click="emit('confirm')">{{
        confirmText
      }}</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
/* 「彻底删除」二次确认警示：危险文字级语义色（--color-danger-ink，明暗两端已调对比度），
   禁止硬编码 hex（design.md 设计语言）。 */
.remove-scope-warn {
  margin: 12px 0 0;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--color-danger-ink);
}
</style>
