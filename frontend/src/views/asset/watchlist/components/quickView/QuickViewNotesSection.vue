<script setup lang="ts">
import DrawerSection from "@/components/ProductDrawer/DrawerSection.vue";
import type { WatchlistItem } from "@/api/watchlist";

/**
 * 「备注」区块：正文可编辑，末行是添加自选日 / 分组 / 标签的元信息。
 *
 * 元信息（原「信息」区块）降为 13px 一行：标签与分组是管理元数据，不是决策信息，
 * 不值得占一个 32px 节奏的独立区块（设计 §6.2）。
 */
defineProps<{
  item: WatchlistItem | null;
  /** 已添加日 · 所属分组 · 标签；缺项由父层跳过，可能为空串 */
  metaText: string;
}>();

const emit = defineEmits<{
  /** 点击「编辑」→ 由页面打开备注编辑弹窗（复用 #1285 的 NotesEditorDialog） */
  "edit-notes": [item: WatchlistItem];
}>();
</script>

<template>
  <DrawerSection title="备注">
    <template #action>
      <el-button
        text
        size="small"
        class="wqv-action-btn"
        @click="item && emit('edit-notes', item)"
      >
        编辑
      </el-button>
    </template>

    <!-- 添加理由与备注是「我当时怎么想的」，比元信息更值得先读 -->
    <p v-if="item?.add_reason" class="wqv-reason">
      <span class="wqv-reason__label">添加理由</span>
      <span class="wqv-reason__text">{{ item.add_reason }}</span>
    </p>

    <p v-if="item?.notes" class="wqv-note">{{ item.notes }}</p>
    <p v-else class="wqv-note wqv-note--empty">暂无备注</p>

    <p v-if="metaText" class="pd-hint wqv-note__meta">{{ metaText }}</p>
  </DrawerSection>
</template>

<style scoped lang="scss">
.wqv-reason {
  display: flex;
  gap: var(--space-2);
  align-items: baseline;
  margin-bottom: var(--space-2);
}

.wqv-reason__label {
  flex: none;
  font-size: var(--text-label);
  font-weight: 500;
  color: var(--text-tertiary-ink);
}

.wqv-reason__text {
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-primary);
  word-break: break-word;
}

.wqv-note {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-secondary);
  word-break: break-word;
  white-space: pre-wrap;
}

.wqv-note--empty {
  color: var(--text-tertiary-ink);
}

.wqv-note__meta {
  margin-top: var(--space-2);
}

/* 区块动作「编辑」：与提醒区块的「调整」同一形态（胶囊 + 描边 + --bg-soft），
   不再与正文同色同形（用户 2026-12-21 反馈）。 */
.wqv-action-btn {
  height: 22px;
  padding: 0 var(--space-2);
  font-size: var(--text-label);
  color: var(--text-secondary);
  background: var(--bg-soft);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-pill);
}

.wqv-action-btn:hover,
.wqv-action-btn:focus-visible {
  color: var(--text-primary);
  background: var(--bg-subtle);
}
</style>
