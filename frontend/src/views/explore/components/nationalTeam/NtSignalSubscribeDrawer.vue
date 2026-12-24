<!-- frontend/src/views/explore/components/nationalTeam/NtSignalSubscribeDrawer.vue -->
<!--
  国家队信号订阅配置抽屉（登录后家庭级）。
  数据契约见 api/ntSignal.ts；判据（档位/方向/类别）与后端 services/nt_signal/derive.py
  严格对齐。本组件只做配置读写与展示，不判定信号。
-->
<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import {
  getNtSignalSubscription,
  updateNtSignalSubscription,
  type NtSignalDirection,
  type NtSignalLevel
} from "@/api/ntSignal";
import type { NtFundfofCategory } from "@/types/nationalTeam";
import {
  effectiveCategoryIds,
  toggleCategorySelection
} from "./ntSubscriptionModel";

const props = defineProps<{
  modelValue: boolean;
  categories: NtFundfofCategory[];
}>();
const emit = defineEmits<{ (e: "update:modelValue", value: boolean): void }>();

const visible = computed({
  get: () => props.modelValue,
  set: value => emit("update:modelValue", value)
});

const loading = ref(false);
const saving = ref(false);
const enabled = ref(false);
const levels = ref<NtSignalLevel[]>(["P1", "P2"]);
const directions = ref<NtSignalDirection[]>(["buy", "sell"]);
const categoryIds = ref<string[]>([]);

/** 核心类别（is_watch=false，6 类）；观察层不提供订阅。 */
const coreCategories = computed(() =>
  props.categories.filter(c => !c.is_watch)
);
/** 后端空数组 = 全部核心类；UI 同样显示为全选，故展示集合要显式展开。 */
const allCategoryIds = computed(() => coreCategories.value.map(c => c.id));
const selectedCategoryIds = computed(() =>
  effectiveCategoryIds(categoryIds.value, allCategoryIds.value)
);

// 阈值由判据固定（P1/P2 不可编辑），不向用户展示 |z| 数值，避免暗示可改。
const LEVEL_OPTIONS = [
  { value: "P1", label: "极端信号" },
  { value: "P2", label: "异动信号" }
] as const;
const DIRECTION_OPTIONS = [
  { value: "buy", label: "护盘（申购）" },
  { value: "sell", label: "减持（赎回）" }
] as const;

async function load() {
  loading.value = true;
  try {
    const { data } = await getNtSignalSubscription();
    enabled.value = data.is_enabled;
    levels.value = data.levels?.length ? data.levels : ["P1", "P2"];
    directions.value = data.directions?.length
      ? data.directions
      : ["buy", "sell"];
    categoryIds.value = [...(data.category_ids || [])];
  } catch {
    ElMessage.error("读取订阅配置失败，请重试");
  } finally {
    loading.value = false;
  }
}

watch(visible, value => {
  if (value) void load();
});

function toggleLevel(value: NtSignalLevel) {
  const idx = levels.value.indexOf(value);
  if (idx >= 0) levels.value.splice(idx, 1);
  else levels.value.push(value);
}
function toggleDirection(value: NtSignalDirection) {
  const idx = directions.value.indexOf(value);
  if (idx >= 0) directions.value.splice(idx, 1);
  else directions.value.push(value);
}
function toggleCategory(id: string) {
  const current = selectedCategoryIds.value;
  if (current.length === 1 && current.includes(id)) {
    ElMessage.warning("至少保留一个关注类别");
    return;
  }
  categoryIds.value = toggleCategorySelection(
    categoryIds.value,
    id,
    allCategoryIds.value
  );
}

async function save() {
  if (!levels.value.length) {
    ElMessage.warning("至少选择一个提醒档位");
    return;
  }
  if (!directions.value.length) {
    ElMessage.warning("至少选择一个方向");
    return;
  }
  saving.value = true;
  try {
    const { data } = await updateNtSignalSubscription({
      is_enabled: enabled.value,
      levels: [...levels.value],
      directions: [...directions.value],
      category_ids: [...categoryIds.value]
    });
    enabled.value = data.is_enabled;
    ElMessage.success(
      enabled.value ? "已订阅，命中信号将在消息盒提醒你" : "已关闭信号订阅"
    );
    visible.value = false;
  } catch {
    ElMessage.error("保存失败，请重试");
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <el-drawer
    v-model="visible"
    title="国家队信号订阅"
    size="420px"
    direction="rtl"
    destroy-on-close
  >
    <div v-loading="loading" class="nt-sub">
      <!-- 主操作：开关 + 一句结果说明，不再铺陈长段导语 -->
      <div class="nt-sub__group nt-sub__group--primary">
        <div class="nt-sub__head">
          <span class="nt-sub__title nt-sub__title--primary">订阅消息</span>
          <el-switch v-model="enabled" />
        </div>
        <p class="nt-sub__hint">命中信号时在消息盒提醒你，每日至多一次。</p>
      </div>

      <div class="nt-sub__group">
        <span class="nt-sub__title">提醒档位</span>
        <div class="nt-sub__chips">
          <button
            v-for="opt in LEVEL_OPTIONS"
            :key="opt.value"
            type="button"
            class="nt-sub__chip"
            :class="{ 'is-on': levels.includes(opt.value) }"
            @click="toggleLevel(opt.value)"
          >
            {{ opt.label }}
          </button>
        </div>
      </div>

      <div class="nt-sub__group">
        <span class="nt-sub__title">方向</span>
        <div class="nt-sub__chips">
          <button
            v-for="opt in DIRECTION_OPTIONS"
            :key="opt.value"
            type="button"
            class="nt-sub__chip"
            :class="{ 'is-on': directions.includes(opt.value) }"
            @click="toggleDirection(opt.value)"
          >
            {{ opt.label }}
          </button>
        </div>
      </div>

      <div class="nt-sub__group">
        <div class="nt-sub__head">
          <span class="nt-sub__title">关注类别</span>
          <span class="nt-sub__hint">默认全选，可单独取消</span>
        </div>
        <div class="nt-sub__chips">
          <button
            v-for="cat in coreCategories"
            :key="cat.id"
            type="button"
            class="nt-sub__chip"
            :class="{ 'is-on': selectedCategoryIds.includes(cat.id) }"
            @click="toggleCategory(cat.id)"
          >
            {{ cat.name }}
          </button>
        </div>
      </div>

      <p class="nt-sub__disclaimer">
        净申赎为全市场统计信号，非特定机构行为；仅供学习研究，不构成投资建议。
      </p>
    </div>

    <template #footer>
      <el-button @click="visible = false">取消</el-button>
      <el-button type="primary" :loading="saving" @click="save"
        >保存订阅</el-button
      >
    </template>
  </el-drawer>
</template>

<style lang="scss" scoped>
.nt-sub {
  display: flex;
  flex-direction: column;
  gap: 22px;
  min-height: 240px;
}

.nt-sub__group {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.nt-sub__group--primary {
  padding: 12px 14px;
  background: var(--bg-soft);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
}

.nt-sub__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.nt-sub__title {
  font-size: var(--text-small);
  font-weight: 500;
  color: var(--text-primary);

  &--primary {
    font-size: var(--text-body);
    font-weight: 600;
  }
}

.nt-sub__hint {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary);
}

.nt-sub__chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.nt-sub__chip {
  padding: 5px 12px;
  font-size: var(--text-label);
  color: var(--text-secondary);
  cursor: pointer;
  background: var(--bg-soft);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-pill);

  &.is-on {
    color: var(--brand-700, #e34f38);
    border-color: var(--brand-700, #e34f38);
  }
}

.nt-sub__disclaimer {
  padding-top: 14px;
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--color-warning-ink);
  border-top: 1px solid var(--border-light);
}
</style>
