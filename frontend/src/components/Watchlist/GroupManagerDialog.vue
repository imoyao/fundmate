<!--
  GroupManagerDialog · 自选分组管理弹窗（强制复用，见 docs/design/components.md）
  - GitHub Labels 风格：白底卡片列表 + 顶部搜索/新建，与「表单填写」彻底解耦。
  - 列表只负责展示：名称胶囊（颜色底）、系统分组标识、hover 行内「编辑/删除」。
  - 新建/编辑由 GroupFormDialog 轻量弹窗承担（点击「新建分组」或某行「编辑」调起）。
  - 自定义分组支持**拖拽 / 键盘（↑↓ Home/End）排序**，顺序落库为 sort_order 并反映到
    自选页顶部 Tab（系统分组固定在前、不参与排序）。
  - props：modelValue(显隐)、allGroups(全部分组，含系统分组)。
  - emits：update:modelValue、groups-changed(增删改/排序后触发，父组件刷新分组列表)。
-->
<template>
  <el-dialog
    :model-value="modelValue"
    title="管理分组"
    :width="'var(--dialog-width-wide)'"
    class="group-manager-dialog"
    :close-on-click-modal="false"
    @update:model-value="handleVisibleChange"
  >
    <div class="group-manager-header">
      <el-input
        v-model="keyword"
        placeholder="搜索分组..."
        aria-label="搜索分组"
        size="large"
        class="group-search"
        clearable
      >
        <template #prefix>
          <el-icon><Search /></el-icon>
        </template>
      </el-input>
    </div>

    <div class="group-list-card">
      <div v-if="noMatches" class="group-empty">未找到匹配的分组</div>
      <template v-else>
        <section v-if="displayedSystem.length" class="group-section">
          <div class="group-section__title">系统分组</div>
          <ul class="group-list">
            <li
              v-for="group in displayedSystem"
              :key="group.key"
              class="group-row group-row--system"
            >
              <span class="group-pill" :style="pillStyle(group.color)">
                {{ group.name }}
              </span>
              <span class="group-badge">系统分组</span>
              <div class="group-row__actions">
                <el-button size="small" text bg disabled>
                  <el-icon class="mr-1"><Edit /></el-icon>编辑
                </el-button>
                <el-button
                  size="small"
                  text
                  bg
                  type="danger"
                  disabled
                  title="系统分组不可删除"
                >
                  <el-icon class="mr-1"><Delete /></el-icon>删除
                </el-button>
              </div>
            </li>
          </ul>
        </section>

        <section class="group-section">
          <div class="group-section__title">自定义分组</div>
          <ul
            v-if="displayedCustom.length"
            ref="customListEl"
            class="group-list"
            aria-label="自定义分组（可拖动排序）"
          >
            <li
              v-for="(group, gi) in displayedCustom"
              :key="group.id"
              class="group-row group-row--custom"
              :class="{ 'group-row--dragging': draggingId === group.id }"
              :data-group-id="group.id"
            >
              <!-- 拖拽抓手：hover/focus 高亮，键盘 ↑↓ Home/End 与拖拽共用同一落库路径 -->
              <span
                class="group-drag-handle"
                :class="{ 'is-disabled': dragDisabled }"
                role="button"
                tabindex="0"
                :aria-label="`调整分组顺序：${group.name}，当前第 ${gi + 1} / ${displayedCustom.length} 位，用上下方向键移动`"
                :title="
                  dragDisabled
                    ? '搜索或保存中不可调整顺序'
                    : `拖动或用方向键调整顺序：${group.name}`
                "
                @click.stop
                @keydown.enter.stop
                @keydown.up.stop.prevent="onKeyMove(group, gi, 'up')"
                @keydown.down.stop.prevent="onKeyMove(group, gi, 'down')"
                @keydown.home.stop.prevent="onKeyMove(group, gi, 'home')"
                @keydown.end.stop.prevent="onKeyMove(group, gi, 'end')"
              >
                <el-icon><Rank /></el-icon>
              </span>

              <span class="group-pill" :style="pillStyle(group.color)">
                {{ group.name }}
              </span>
              <span class="group-stat">{{ group.count ?? 0 }} 项</span>

              <div class="group-row__actions">
                <el-button size="small" text bg @click="openEdit(group)">
                  <el-icon class="mr-1"><Edit /></el-icon>编辑
                </el-button>
                <el-popconfirm
                  title="确定删除该分组？"
                  confirm-button-text="删除"
                  cancel-button-text="取消"
                  @confirm="deleteGroup(group.id)"
                >
                  <template #reference>
                    <el-button size="small" text bg type="danger">
                      <el-icon class="mr-1"><Delete /></el-icon>删除
                    </el-button>
                  </template>
                </el-popconfirm>
              </div>
            </li>
          </ul>
          <div v-else class="group-empty group-empty--inline">
            暂无自定义分组，点击下方「新建分组」
          </div>
          <!-- 新建分组：置于自定义分组段末尾，紧挨分组名（GitHub Labels 风格） -->
          <ul class="group-list">
            <li
              class="group-row group-row--create"
              role="button"
              tabindex="0"
              @keydown.enter="openCreate"
              @click="openCreate"
            >
              <el-icon class="mr-1"><Plus /></el-icon>
              新建分组
            </li>
          </ul>
        </section>
      </template>
      <!-- 键盘重排结果播报（视觉上只是换位；不播报则屏幕阅读器用户感知不到） -->
      <p class="a11y-live" role="status" aria-live="polite">{{ announce }}</p>
    </div>

    <GroupFormDialog
      v-model="showForm"
      :group="editingGroup"
      :used-colors="usedColors"
      @saved="onFormSaved"
    />
  </el-dialog>
</template>

<script setup lang="ts">
import { ref, computed } from "vue";
import { ElMessage } from "element-plus";
import { Edit, Delete, Plus, Search, Rank } from "@element-plus/icons-vue";
import type { WatchlistGroup } from "@/api/watchlist";
import { deleteWatchlistGroup } from "@/api/watchlist";
import GroupFormDialog from "./GroupFormDialog.vue";
import { keyboardTarget } from "./groupOrder";
import { useGroupOrder } from "./useGroupOrder";
import { useGroupDragSort } from "./useGroupDragSort";

const props = defineProps<{
  modelValue: boolean;
  allGroups: WatchlistGroup[];
}>();

const emit = defineEmits<{
  (e: "update:modelValue", value: boolean): void;
  (e: "groups-changed"): void;
}>();

const keyword = ref("");
const showForm = ref(false);
const editingGroup = ref<WatchlistGroup | null>(null);

const { customList, saving, announce, applyOrder, moveByKeyboard } =
  useGroupOrder(
    () => props.allGroups,
    () => emit("groups-changed")
  );

const searching = computed(() => keyword.value.trim().length > 0);
/** 搜索过滤中/落库中禁用拖拽与键盘重排：对子集重排没有明确语义 */
const dragDisabled = computed(() => searching.value || saving.value);

function matchesKeyword(group: WatchlistGroup): boolean {
  const kw = keyword.value.trim().toLowerCase();
  return !kw || (group.name ?? "").toLowerCase().includes(kw);
}

const displayedSystem = computed(() =>
  props.allGroups.filter(g => g.is_system && matchesKeyword(g))
);
const displayedCustom = computed(() =>
  customList.value.filter(g => matchesKeyword(g))
);
const noMatches = computed(
  () =>
    searching.value &&
    displayedSystem.value.length === 0 &&
    displayedCustom.value.length === 0
);

const customListEl = ref<HTMLElement | null>(null);
const { draggingId } = useGroupDragSort({
  container: customListEl,
  getIds: () => customList.value.map(g => g.id as number),
  disabled: dragDisabled,
  onReorder: orderedIds => applyOrder(orderedIds)
});

function onKeyMove(
  group: WatchlistGroup,
  index: number,
  key: "up" | "down" | "home" | "end"
) {
  if (dragDisabled.value) return;
  const total = customList.value.length;
  void moveByKeyboard(
    index,
    keyboardTarget(index, key, total),
    group.name ?? ""
  );
}

const usedColors = computed(
  () => props.allGroups.map(g => g.color).filter(Boolean) as string[]
);

function pillStyle(color: string | null) {
  const c = color || "#e07a6b";
  return {
    backgroundColor: `${c}22`,
    color: c,
    borderColor: c
  };
}

function handleVisibleChange(value: boolean) {
  emit("update:modelValue", value);
}

function openCreate() {
  editingGroup.value = null;
  showForm.value = true;
}

function openEdit(group: WatchlistGroup) {
  if (group.is_system) return;
  editingGroup.value = group;
  showForm.value = true;
}

function onFormSaved() {
  emit("groups-changed");
}

const deleteGroup = async (groupId: number) => {
  try {
    await deleteWatchlistGroup(groupId);
    ElMessage.success("分组已删除");
    emit("groups-changed");
  } catch (e: unknown) {
    ElMessage.error("删除分组失败");
  }
};
</script>

<!-- 样式外置（同 WatchlistSummaryBar.vue 范式）：.vue 单文件行数只减不增（400 行上限），
     需新增样式请改 ./groupManagerDialog.css，不要把 <style> 搬回来。 -->
<style scoped src="./groupManagerDialog.css"></style>
