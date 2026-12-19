<!--
  通知设置 · /settings/notifications（站内提醒设置中心，2026-12-18；
  2026-12-19 并入消息中心统一 shell §13）

  只放「站内消息怎么提醒我」的三件事：弹窗总开关 / 静音哪些类别 / 多久看一眼。
  不管消息内容本身（那是各业务能力的配置），也不做站外推送（#508 未做）。
  入口：消息中心页签「通知设置」与提醒规则页的「通知设置」按钮。
-->
<template>
  <div class="np-page">
    <NotificationHubShell subtitle="站内提醒的开关与范围。">
      <div class="np-shell">
        <section class="np-card">
          <SectionHeader
            title="站内提醒"
            info="应用内弹窗提醒只在你打开本站页面时生效；关闭页面后不会补发。"
          />
          <div class="np-row">
            <span class="np-row__label">页内弹窗提醒</span>
            <el-switch
              v-model="enabledDraft"
              aria-label="页内弹窗提醒"
              @change="onToggle"
            />
          </div>
          <p class="np-hint">
            打开后，新到的未读消息会在页面右下角弹出一条提示；关掉后仍可在铃铛里看到未读数。
          </p>
        </section>

        <section class="np-card">
          <SectionHeader
            title="提醒类别"
            info="取消勾选的类别仍会进入消息盒，只是不弹窗。"
          />
          <div class="np-checks">
            <el-checkbox
              v-for="opt in NOTIFICATION_CATEGORY_OPTIONS"
              :key="opt.value"
              :model-value="!isMuted(opt.value)"
              :disabled="!enabledDraft"
              @change="checked => onToggleCategory(opt.value, Boolean(checked))"
            >
              {{ opt.label }}
            </el-checkbox>
          </div>
          <p class="np-hint">
            「待办」类消息（如对账中心待处理项）不会因为类别静音而消失于消息盒。
          </p>
        </section>

        <section class="np-card">
          <SectionHeader title="查看频率" info="多久检查一次有没有新消息。" />
          <div class="np-interval">
            <SegmentedControl
              :model-value="intervalDraft"
              :options="intervalOptions"
              block
              aria-label="提醒查看频率"
              @update:model-value="onIntervalChange"
            />
          </div>
          <p class="np-hint">
            只在页面打开时轮询。时间越短越及时，对后端请求也越多（默认 1
            分钟）。
          </p>
        </section>
      </div>
    </NotificationHubShell>
  </div>
</template>

<script setup lang="ts">
import { computed, onActivated, onMounted, ref, watch } from "vue";
import { useRoute } from "vue-router";
import NotificationHubShell from "@/components/NotificationHubShell/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import { useMultiTagsStoreHook } from "@/store/modules/multiTags";
import { useNotificationPushPrefs } from "@/composables/useNotificationPush";
import {
  NOTIFICATION_CATEGORY_OPTIONS,
  PUSH_INTERVAL_OPTIONS,
  type NotificationPushPrefs
} from "@/utils/notificationPush";
import type { NotificationCategory } from "@/api/notification";

defineOptions({ name: "NotificationSettings" });

const route = useRoute();
const registerTag = () => {
  useMultiTagsStoreHook().handleTags("push", {
    path: route.path,
    name: route.name as string,
    meta: {
      title: route.meta.title || "通知设置",
      ...(route.meta as Record<string, unknown>)
    }
  });
};

const { prefs, save } = useNotificationPushPrefs();

const enabledDraft = ref(prefs.value.enabled);
const intervalDraft = ref<number>(prefs.value.intervalSec);

// 云端偏好是异步合并的（useSyncedPreference 的「最近修改时间取胜」）：云端值到了要
// 同步到表单草稿，否则窗口一直显示本地旧值。
watch(
  prefs,
  next => {
    enabledDraft.value = next.enabled;
    intervalDraft.value = next.intervalSec;
  },
  { deep: true }
);

const intervalOptions = computed(() =>
  PUSH_INTERVAL_OPTIONS.map(o => ({ label: o.label, value: o.value }))
);

const isMuted = (category: NotificationCategory) =>
  prefs.value.mutedCategories.includes(category);

/** 所有写动作都走这里：内存 → 本地 → 云端（useSyncedPreference.save） */
function commit(next: Partial<NotificationPushPrefs>): void {
  save({ ...prefs.value, ...next });
}

function onToggle(value: boolean): void {
  enabledDraft.value = value;
  commit({ enabled: value });
}

function onToggleCategory(
  category: NotificationCategory,
  checked: boolean
): void {
  const rest = prefs.value.mutedCategories.filter(c => c !== category);
  commit({ mutedCategories: checked ? rest : [...rest, category] });
}

function onIntervalChange(value: number | string): void {
  const next = Number(value);
  if (!Number.isFinite(next) || next === prefs.value.intervalSec) return;
  intervalDraft.value = next;
  commit({ intervalSec: next });
}

onMounted(registerTag);
onActivated(registerTag);
</script>

<style scoped lang="scss">
.np-page {
  min-height: 100%;
  padding: var(--space-5);
  background-color: var(--bg-page);
}

.np-shell {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
  max-width: 900px;
  margin: var(--space-5) auto 0;
}

.np-card {
  padding: var(--space-4);
  background-color: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
}

.np-row {
  display: flex;
  gap: var(--space-3);
  align-items: center;
  justify-content: space-between;
  padding: var(--space-2) 0;
}

.np-row__label {
  font-size: var(--text-body);
  color: var(--text-primary);
}

.np-checks {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  padding: var(--space-2) 0;
}

.np-interval {
  padding: var(--space-2) 0;
}

.np-hint {
  margin: var(--space-2) 0 0;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-tertiary-ink);
}
</style>
