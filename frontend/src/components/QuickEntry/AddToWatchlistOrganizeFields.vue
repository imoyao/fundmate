<template>
  <!-- 置顶开关 -->
  <div v-if="showPin" class="mt-3 flex items-center justify-between">
    <span class="text-xs" :style="{ color: 'var(--text-secondary)' }"
      >置顶到首页</span
    >
    <el-switch v-model="pinToTopModel" size="small" />
  </div>

  <!-- 分组选择 -->
  <div class="mt-3">
    <span class="text-xs mb-1 block" :style="{ color: 'var(--text-secondary)' }"
      >加入分组（可选）</span
    >
    <div class="flex items-center gap-2">
      <el-select
        v-model="groupIdsModel"
        multiple
        filterable
        :reserve-keyword="false"
        placeholder="选择分组"
        class="flex-1 min-w-0"
        size="small"
      >
        <el-option
          v-for="g in groups"
          :key="g.id"
          :label="g.name"
          :value="g.id"
        >
          <div class="flex items-center gap-2">
            <span
              class="w-3 h-3 rounded-full"
              :style="{
                backgroundColor: g.color || 'var(--text-disabled)'
              }"
            />
            <span>{{ g.name }}</span>
          </div>
        </el-option>
      </el-select>
      <el-button
        aria-label="新建分组"
        size="small"
        class="inline-add-btn"
        @click="emit('create-group')"
      >
        <IconifyIconOffline icon="ep:plus" />
      </el-button>
    </div>
  </div>

  <!-- 标签选择 -->
  <div class="mt-3">
    <span class="text-xs mb-1 block" :style="{ color: 'var(--text-secondary)' }"
      >标签（可选）</span
    >
    <div class="flex items-center gap-2">
      <el-select
        v-model="tagIdsModel"
        multiple
        filterable
        :reserve-keyword="false"
        collapse-tags
        collapse-tags-tooltip
        :max-collapse-tags="2"
        placeholder="选择标签"
        class="flex-1 min-w-0 tag-select"
        size="small"
        filter-placeholder="搜索标签"
      >
        <el-option
          v-for="tag in sortedTags"
          :key="tag.id"
          :label="tag.name"
          :value="tag.id"
        >
          <div class="flex items-center gap-2">
            <span
              class="w-3 h-3 rounded-full"
              :style="{
                backgroundColor: tag.color || 'var(--text-disabled)'
              }"
            />
            <span>{{ tag.name }}</span>
          </div>
        </el-option>
        <template #footer>
          <div class="tag-select__footer">
            共 {{ tags.length }} 个标签 · 输入关键字筛选
          </div>
        </template>
      </el-select>
      <el-button
        aria-label="新建标签"
        size="small"
        class="inline-add-btn"
        @click="emit('create-tag')"
      >
        <IconifyIconOffline icon="ep:plus" />
      </el-button>
    </div>
  </div>
</template>

<script setup lang="ts">
// 已选资产的「归组编排」区：置顶开关 + 加入分组 + 标签，行内「+」复用全局新建弹窗。
// #980 拆分自 AddToWatchlistModal.vue，受控 v-model，状态留在父层（脏检查要读它）。
// 多根片段：与拆分前 DOM 结构一致，父层不必多包一层 div。
import { computed } from "vue";
import { Icon as IconifyIconOffline } from "@iconify/vue";
import type { WatchlistGroup, WatchlistTag } from "@/api/watchlist";

const props = defineProps<{
  /** 已在自选时隐藏置顶开关（原 v-if="!assetAlreadyExists"） */
  showPin: boolean;
  pinToTop: boolean;
  groupIds: number[];
  tagIds: number[];
  groups: WatchlistGroup[];
  tags: WatchlistTag[];
}>();
const emit = defineEmits<{
  "update:pinToTop": [value: boolean];
  "update:groupIds": [value: number[]];
  "update:tagIds": [value: number[]];
  /** 点行内「+」：打开父层的「新建分组」弹窗 */
  "create-group": [];
  /** 点行内「+」：打开父层的「新建标签」弹窗 */
  "create-tag": [];
}>();

const pinToTopModel = computed({
  get: () => props.pinToTop,
  set: val => emit("update:pinToTop", val)
});
const groupIdsModel = computed({
  get: () => props.groupIds,
  set: val => emit("update:groupIds", val)
});
const tagIdsModel = computed({
  get: () => props.tagIds,
  set: val => emit("update:tagIds", val)
});

/** 已选标签前置：标签多时下拉前几行就是当前选择，不必逐条翻找 */
const sortedTags = computed(() => {
  const selected = new Set(props.tagIds);
  return [...props.tags].sort(
    (a, b) => Number(selected.has(b.id)) - Number(selected.has(a.id))
  );
});
</script>

<style scoped>
/* 标签选中样式：使用品牌色系统 */
.tag-select :deep(.el-select__tags .el-tag) {
  padding: 0 8px;
  margin: 2px 4px 2px 0;
  color: var(--brand-700);
  background-color: var(--brand-100);
  border-color: var(--brand-400);
}

.tag-select__footer {
  padding: var(--space-2) var(--space-3);
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
  text-align: center;
  border-top: 1px solid var(--border-light);
}

/* 行内「+」只补正方形几何：高度 32px / 圆角 --radius-button / 配色与 hover
   全部继承全局 el-button--small（design.md Button 表），不再自写正圆按钮 */
.inline-add-btn {
  width: 32px;
  padding: 0;
}
</style>
