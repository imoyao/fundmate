<script setup lang="ts">
/**
 * 自选头部「操作区」（2026-12-23 从 WatchlistHeadPrimary 抽出）：
 * 控件从 10 个收到 5 个，低频动作进两个下拉。
 *
 * 分层判据（不要凭感觉挪）：主操作常驻、有状态的操作常驻；「进去一次就用完」的低频动作
 * 收进下拉，靠空态入口与一次性引导补发现性（后者在 EmptyState 里）。
 * - 常驻：刷新、实时估值、记一笔、提醒中心、导入▾、更多▾、添加自选（primary 由父级渲染）
 * - 导入▾：AI 导入 / 从且慢导入自选 / 从天天基金导入自选
 * - 更多▾：自选体检、导出、管理、解除同步（两个来源）
 *
 * 纯展示 + 事件转发：业务状态全部在 toolbar/data 两个 composable 里。
 */
import { ref } from "vue";
import { IconifyIconOffline } from "@/components/ReIcon";
import type { useWatchlistToolbar } from "@/composables/useWatchlistToolbar";
import type { useWatchlistData } from "@/composables/useWatchlistData";
import WatchlistSyncEntry from "./WatchlistSyncEntry.vue";

const props = defineProps<{
  toolbar: ReturnType<typeof useWatchlistToolbar>;
  data: ReturnType<typeof useWatchlistData>;
  /** 实时估值开关按钮文案（tooltip 与 aria-label 共用） */
  toggleBtnText: string;
}>();

const emit = defineEmits<{
  (e: "toggle-realtime"): void;
  (e: "open-checkup"): void;
  (e: "open-alert-center"): void;
  (e: "open-quick-entry"): void;
  (e: "sync-applied"): void;
}>();

const syncEntry = ref<InstanceType<typeof WatchlistSyncEntry> | null>(null);

function importFrom(provider: "qieman" | "ttfund") {
  syncEntry.value?.openProvider(provider);
}

function detachFrom(provider: "qieman" | "ttfund") {
  syncEntry.value?.openDetach(provider);
}

// 页面级入口（空态「从平台导入」）也要唤起同一份弹窗：暴露给父级，不另长一份。
defineExpose({ openProvider: importFrom, openDetach: detachFrom });
</script>

<template>
  <div class="head-primary__actions">
    <!-- 常驻：刷新（每次进来都可能用，藏起来等于让用户找不到最新数据） -->
    <el-tooltip content="刷新" placement="bottom">
      <el-button
        circle
        class="icon-tool-btn"
        aria-label="刷新"
        @click="props.data.fetchData()"
      >
        <IconifyIconOffline icon="ep:refresh" />
      </el-button>
    </el-tooltip>

    <!-- 实时估值：有开/关状态，必须常驻才能看出状态 -->
    <el-tooltip :content="toggleBtnText" placement="bottom">
      <el-button
        circle
        class="icon-tool-btn"
        :aria-label="toggleBtnText"
        :class="{ 'is-active': toggleBtnText.includes('关闭') }"
        @click="emit('toggle-realtime')"
      >
        <IconifyIconOffline icon="ep:lightning" />
      </el-button>
    </el-tooltip>

    <div class="head-divider" aria-hidden="true" />

    <!-- 记一笔：用户高频动作且有 N 快捷键，留在外面 -->
    <el-button
      plain
      class="head-secondary-btn"
      aria-label="记一笔"
      @click="emit('open-quick-entry')"
    >
      <IconifyIconOffline icon="ep:edit-pen" class="mr-1" />
      记一笔
    </el-button>

    <!-- 提醒中心：用户 2026-12-19 明确要求这里是**带文字**的入口（纯图标看不出是按钮），
         故此按钮常驻，不进下拉；它也是「有什么事发生」的唯一视觉提示位。 -->
    <el-button
      plain
      class="head-secondary-btn"
      aria-label="提醒中心"
      @click="emit('open-alert-center')"
    >
      <IconifyIconOffline icon="ep:bell" class="mr-1" />
      提醒中心
    </el-button>

    <!-- 导入：把数据带进来（AI 截图 / 平台关注），一个入口三种来源 -->
    <el-dropdown trigger="click">
      <el-button plain class="head-secondary-btn">
        <IconifyIconOffline icon="ep:download" class="mr-1" />
        导入
        <IconifyIconOffline icon="ep:arrow-down" class="ml-1" />
      </el-button>
      <template #dropdown>
        <el-dropdown-menu>
          <el-dropdown-item @click="props.toolbar.openOcrDialog()">
            AI 导入（截图 / 文件）
          </el-dropdown-item>
          <el-dropdown-item divided @click="importFrom('qieman')">
            从且慢导入自选
          </el-dropdown-item>
          <el-dropdown-item @click="importFrom('ttfund')">
            从天天基金导入自选
          </el-dropdown-item>
        </el-dropdown-menu>
      </template>
    </el-dropdown>

    <!-- 更多：低频但需要时找得到（带图标+文字，不做图标墙） -->
    <el-dropdown trigger="click">
      <el-button plain class="head-secondary-btn" aria-label="更多操作">
        更多
        <IconifyIconOffline icon="ep:arrow-down" class="ml-1" />
      </el-button>
      <template #dropdown>
        <el-dropdown-menu>
          <el-dropdown-item @click="emit('open-checkup')">
            <IconifyIconOffline icon="ep:data-analysis" class="mr-1" />
            自选体检
          </el-dropdown-item>
          <el-dropdown-item @click="props.data.exportData()">
            <IconifyIconOffline icon="ep:document" class="mr-1" />
            导出自选
          </el-dropdown-item>
          <el-dropdown-item divided @click="props.toolbar.openSettingsDrawer()">
            <IconifyIconOffline icon="ep:setting" class="mr-1" />
            管理分组与标签
          </el-dropdown-item>
          <el-dropdown-item divided @click="detachFrom('qieman')">
            解除且慢同步
          </el-dropdown-item>
          <el-dropdown-item @click="detachFrom('ttfund')">
            解除天天基金同步
          </el-dropdown-item>
        </el-dropdown-menu>
      </template>
    </el-dropdown>

    <!-- 同步弹窗宿主：挂在操作区里，导入/解除都由上面的下拉触发 -->
    <WatchlistSyncEntry ref="syncEntry" @applied="emit('sync-applied')" />
  </div>
</template>

<style scoped>
.head-primary__actions {
  display: flex;
  gap: 8px;
  align-items: center;
}

.head-divider {
  flex-shrink: 0;
  width: 1px;
  height: 20px;
  margin: 0 2px;
  background-color: var(--border-light);
}
</style>
