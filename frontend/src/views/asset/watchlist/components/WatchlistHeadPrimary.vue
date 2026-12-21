<script setup lang="ts">
/* eslint-disable vue/no-mutating-props -- 状态注入模式：toolbar/data/groups 为
   composable 实例 prop，经 computed get/set 桥接修改其内部 ref 属有意设计
   （与 WatchlistFilterBar 同模式） */
import { computed } from "vue";
import { IconifyIconOffline } from "@/components/ReIcon";
import SearchInput from "@/components/SearchInput/index.vue";
import type { useWatchlistGroups } from "@/composables/useWatchlistGroups";
import type { useWatchlistToolbar } from "@/composables/useWatchlistToolbar";
import type { useWatchlistData } from "@/composables/useWatchlistData";

/**
 * 双行分区头部「第一行」.head-primary（#980 P0-b 拆分自 index.vue，零行为变更）：
 * 批量模式 = 整行切换为批量工具条；正常模式 = 搜索占左、快捷工具图标
 * （刷新/导出/AI 导入/实时估值）+ 核心操作（管理/添加自选）居右。
 * 不吸顶：作为滚动内容首行，下滚时自然滚出视口（搜索框「自动隐藏」）。
 * 纯展示 + 事件转发：状态全部在 toolbar/data/groups 三个 composable，本组件不持有业务状态。
 */
const props = defineProps<{
  toolbar: ReturnType<typeof useWatchlistToolbar>;
  data: ReturnType<typeof useWatchlistData>;
  groups: ReturnType<typeof useWatchlistGroups>;
  /** 实时估值开关按钮文案（来自 useWatchlistValuation.toggleBtnText） */
  toggleBtnText: string;
}>();

const emit = defineEmits<{
  /** 实时估值开关点击 → 页面转发 realtime.toggle()（realtime 不注入本组件） */
  (e: "toggle-realtime"): void;
  /** 自选体检入口 → 页面 router.push（保持本组件纯展示 + 事件转发） */
  (e: "open-checkup"): void;
  /** 提醒中心入口（源 CNB #1684）→ 页面 router.push */
  (e: "open-alert-center"): void;
  /** 记一笔：转发到页面 → emitter → layout 打开记账抽屉（#3869） */
  (e: "open-quick-entry"): void;
}>();

// 状态注入模式：toolbar 内部 ref 经 computed get/set 桥接双向绑定（v-model）
const searchKeyword = computed({
  get: () => props.toolbar.searchKeyword.value,
  set: (value: string) => {
    props.toolbar.searchKeyword.value = value;
  }
});
const batchMoveGroupId = computed({
  get: () => props.toolbar.batchMoveGroupId.value,
  set: (value: number | undefined) => {
    props.toolbar.batchMoveGroupId.value = value;
  }
});
</script>

<template>
  <div class="head-primary">
    <!-- 批量模式：第一行整行切换为批量工具条 -->
    <template v-if="toolbar.batchMode.value">
      <span
        class="text-sm font-medium shrink-0"
        :style="{ color: 'var(--text-primary)' }"
      >
        已选 {{ toolbar.selectedItems.value.length }} 项
      </span>
      <el-select
        v-model="batchMoveGroupId"
        placeholder="移动到分组"
        class="batch-move-select"
        clearable
        @change="data.handleBatchMoveToGroup"
      >
        <el-option
          v-for="group in groups.customGroups.value"
          :key="group.id"
          :label="group.name"
          :value="group.id"
        >
          <div class="flex items-center gap-2">
            <!-- 数据色例外：分组色为用户数据（非设计令牌），缺失时回退中性 token -->
            <span
              class="w-2.5 h-2.5 rounded-full"
              :style="{
                backgroundColor: group.color || 'var(--text-tertiary)'
              }"
            />
            <span>{{ group.name }}</span>
          </div>
        </el-option>
      </el-select>
      <el-button
        class="batch-delete-btn"
        :disabled="toolbar.selectedItems.value.length === 0"
        @click="data.handleBatchDelete"
      >
        <IconifyIconOffline icon="ep:delete" class="mr-1" />
        删除选中
      </el-button>
      <el-button type="primary" @click="toolbar.toggleBatchMode">
        退出批量模式
      </el-button>
    </template>

    <!-- 正常模式：搜索占左、核心操作 + 快捷工具居右，中间留白呼吸。
         布局修订（2026-09-05）：原第二行的「刷新/导出/AI 导入/实时估值」图标组
         并入本行（用户反馈第二行因分组 Tab + 筛选 + 图标组共挤一行显拥挤、
         本行反而空），行内从左到右为「图标组(次级工具) | 管理(次级) | 添加自选
         (主 CTA 最右)」，图标组前不再加 divider（其左侧本就是行间留白）。 -->
    <template v-else>
      <div class="head-primary__search">
        <SearchInput
          :model-value="searchKeyword"
          size="md"
          aria-label="搜索自选"
          placeholder="按代码或名称过滤，如 000001、易方达"
          @update:model-value="searchKeyword = $event"
          @input="data.debounceSearch"
        />
      </div>
      <div class="head-primary__actions">
        <!-- 快捷工具图标组（原 WatchlistFilterBar #actions，2026-09-05 上移本行）：
             刷新 / 导出 / AI 导入 / 自选体检 / 实时估值开关。实时开启态品牌色高亮见 .icon-tool-btn.is-active -->
        <div v-if="!toolbar.batchMode.value" class="header-actions">
          <el-tooltip content="刷新" placement="bottom">
            <el-button
              circle
              class="icon-tool-btn"
              aria-label="刷新"
              @click="data.fetchData()"
            >
              <IconifyIconOffline icon="ep:refresh" />
            </el-button>
          </el-tooltip>

          <el-tooltip content="导出" placement="bottom">
            <el-button
              circle
              class="icon-tool-btn"
              aria-label="导出"
              @click="data.exportData"
            >
              <IconifyIconOffline icon="ep:download" />
            </el-button>
          </el-tooltip>

          <el-tooltip content="AI 导入" placement="bottom">
            <el-button
              circle
              class="icon-tool-btn"
              aria-label="AI 导入"
              @click="toolbar.openOcrDialog"
            >
              <IconifyIconOffline icon="ep:magic-stick" />
            </el-button>
          </el-tooltip>

          <!-- 自选体检入口（2026-12-17 重构）：从下拉事实卡迁到图标区，一点直达深度页 -->
          <el-tooltip content="自选体检" placement="bottom">
            <el-button
              circle
              class="icon-tool-btn"
              aria-label="自选体检"
              @click="emit('open-checkup')"
            >
              <IconifyIconOffline icon="ep:data-analysis" />
            </el-button>
          </el-tooltip>

          <!-- 实时估值开关：开启 = 品牌色高亮（tooltip「关闭实时估值」），关闭 = 中性弱化 -->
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
        </div>
        <!-- 图标组与核心操作之间的细分隔线（design.md 卡片内分割线） -->
        <div class="head-divider" aria-hidden="true" />
        <!-- 提醒中心（CNB #1684）：带文字次级按钮，与「管理」同型（plain/32px） -->
        <el-button
          plain
          class="head-secondary-btn"
          aria-label="提醒中心"
          @click="emit('open-alert-center')"
        >
          <IconifyIconOffline icon="ep:bell" class="mr-1" />
          提醒中心
        </el-button>
        <!-- 记一笔（#3869）：隐藏 FAB 页的常驻入口，复用次级按钮样式，走 emitter 与 N 快捷键同源 -->
        <el-button
          plain
          class="head-secondary-btn"
          aria-label="记一笔"
          @click="emit('open-quick-entry')"
        >
          <IconifyIconOffline icon="ep:edit-pen" class="mr-1" />
          记一笔
        </el-button>
        <el-button
          plain
          class="head-secondary-btn"
          @click="toolbar.openSettingsDrawer"
        >
          <IconifyIconOffline icon="ep:setting" class="mr-1" />
          管理
        </el-button>
        <el-button type="primary" @click="toolbar.openAddDialog">
          <IconifyIconOffline icon="ep:plus" class="mr-1" />
          添加自选
        </el-button>
      </div>
    </template>
  </div>
</template>

<style scoped>
/* 双行分区头部（#1281）：第一行 .head-primary = 搜索 + 图标组（刷新/导出/AI导入/体检/
   实时估值） + 核心操作（提醒中心/记一笔/管理/添加自选，主 CTA 最右）；第二行由
   WatchlistFilterBar 承载筛选。两行各自 justify-between，控件同一基线居中，
   尺寸三级梯度（主 36 / 次 32 / 纯图标 28，见 .head-primary__actions）。 */

/* 搜索 + 核心操作区：高度由内容撑出，与下方筛选行间距 12px（--space-3）。
   （2026-09-06 呼吸感回调：原 6px 使「搜索行 / 分组筛选行 / 表头」三带几乎贴合成
   一条，缺少分区层级；回到规范间距后各带边界可辨，代价约 6px 首屏高度。）
   不吸顶：作为滚动内容首行，页面下滚时自然滚出视口（即「搜索框自动隐藏」），
   无需 JS 收起动画。

   ⚠️ 本行**禁止再挂 max-height + overflow:hidden**（2026-10-09 用户反馈修复）：
   那是折叠态机制 2026-09-05 废弃后留下的天花板，行内控件高度却各有各的来源
   ——图标按钮当时实际 42px（见 .icon-tool-btn 注释），被 40px 的盖子切掉上下
   各 1px，圆按钮渲染成「上下压扁的椭圆」。要收敛溢出请在控件本身收尺寸，
   不要在容器上盖盖子；该组合由 scripts/guard_control_clip.py 拦截。 */
.head-primary {
  display: flex;
  gap: var(--space-3);
  align-items: center;
  justify-content: space-between;
  margin-bottom: var(--space-3);
}

/* 搜索区：理想宽 360px，容器紧张时可收缩（#2354）。
   宽度要跟着 placeholder 长度走，不是跟着「够不够打字」走：
   - 2026-09-05 定 240px，当时 placeholder 只有「搜索自选...」4~6 字；
   - #2354 把提示与示例整体写进 placeholder，240px 会把文案截断成
     「按代码或名称过…」——提示等于没写。故放宽到 360px（14px 字，扣掉
     前缀图标与内距后约 313px 可用，当前文案约 256px，留 ~55px 余量）。
   **不用** flex:1 + max-width：那会把输入框拉到 560px、与右侧按钮组失衡
   （2026-09-05 已否定过一次，不回退）。改为「理想宽固定 + 允许收缩」：
   容器不够时（窄屏 / 侧栏展开）输入框变窄，而不是把右侧按钮组挤出容器。
   `max-width: 100%` 必须由输入框自己承担——外层 flex-shrink 只让 .head-primary__search
   收缩，不负责裁子元素。 */
.head-primary__search {
  display: flex;
  flex: 0 1 auto;
  gap: 8px;
  align-items: center;
  min-width: 0;
}

/* 核心操作按钮组：次级（管理）32px + 主按钮（添加自选）36px，同一垂直基线居中。
   尺寸规范（2026-09-05）：主按钮 36 / 次级文字按钮 32 / 纯图标按钮 28。 */
.head-primary__actions {
  display: flex;
  flex-shrink: 0;
  gap: var(--space-2);
  align-items: center;
}

.head-primary__actions :deep(.el-button--primary) {
  height: 36px;
}

/* 次级文字按钮显式钉 32px（design.md 工具条三级梯度：主 36 / 次 32 / 纯图标 28）。
   不写死就会跟着 EP 的默认档走（现为 32px）——那是别人的数字，不是我们的规范；
   「提醒中心」与「管理」同档是 owner 原话，两者共用这一条。 */
.head-primary__actions :deep(.head-secondary-btn) {
  height: 32px;
}

/* 快捷工具图标组（原 FilterBar #actions，2026-09-05 上移 head-primary）：等距排布 */
.header-actions {
  display: flex;
  flex-shrink: 0;
  gap: 8px;
  align-items: center;
}

.header-actions :deep(.el-button + .el-button) {
  margin-left: 0;
}

/* 快捷图标组与核心操作（管理/添加自选）之间的细分隔线 */
.head-divider {
  flex-shrink: 0;
  width: 1px;
  height: 20px;
  margin: 0 2px;
  background-color: var(--border-light);
}

/* 轻量图标操作按钮（刷新/导出/AI导入/体检/实时估值）
   尺寸规范：纯图标按钮统一 28×28（与主按钮 36、次级按钮 32 形成三级梯度）；
   默认中性弱化线框，hover 提亮；实时开关开启态填品牌实底

   热区补偿（#1834）：28×28 的可点区域低于 44×44 的可及性下限，故视觉保持 28、
   命中区扩到 40×40。**命中区必须用 ::after 伪元素，禁止用 padding 扩**
   （2026-10-09 用户反馈修复）：padding 与 border 同样绘制在 border-box 上，
   旧写法 `content-box + width 28 + padding 6 + border 1` 算出来的可见圆是
   **42px**——既比规范大一圈，又被 .head-primary 的 max-height 40px 切掉上下
   各 1px，成了「上下压扁的椭圆」。伪元素不参与布局、不画背景，视觉才是 28px 正圆。 */
.icon-tool-btn {
  position: relative; /* ::after 热区的定位锚点（EP 的 .el-button 自带，显式声明免得依赖上游） */
  box-sizing: border-box;
  width: 28px;
  height: 28px;
  padding: 0;
  color: var(--text-tertiary-ink);
  background-color: transparent;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-pill);
  transition:
    color 150ms ease,
    background-color 150ms ease,
    border-color 150ms ease;
}

/* 命中区补偿：28 + 6×2 = 40×40（伪元素在按钮绘制区之外，不撑布局、不挡样式） */
.icon-tool-btn::after {
  position: absolute;
  inset: -6px;
  content: "";
}

.icon-tool-btn:hover {
  color: var(--text-primary);
  background-color: var(--bg-hover);
}

/* 实时开启态：品牌色实底高亮——开关在图标组里是否可见/是否已开，一眼可辨 */
.icon-tool-btn.is-active {
  /* #1600：文字原用 --brand-100，但该令牌在暗色下翻成深色 #2D1612 → 在实底上仅 3.65:1；
     改用 --text-inverse（两套主题恒为 #fff），亮 4.92:1 / 暗 4.66:1 均达 AA。 */
  color: var(--text-inverse);
  background-color: var(--brand-solid);
  border-color: var(--brand-solid);
}

.icon-tool-btn.is-active:hover {
  background-color: var(--brand-solid-hover);
  border-color: var(--brand-solid-hover);
}

/* 批量模式：移动到分组下拉。
   视觉走 #1772 输入基线（底 / 边 / hover / focus / 圆角全由 --input-* 驱动）。
   原先那三条以 `.el-input__wrapper` 为目标的 :deep 规则全是死规则 ——
   el-select 渲染的是 .el-select__wrapper，树里根本没有 .el-input__wrapper，
   故删除零影响。 */
.batch-move-select {
  width: 160px;
}

/* 批量模式：删除选中（幽灵危险按钮） */
.batch-delete-btn {
  color: var(--color-danger);
  background-color: transparent;
  border: 1px solid var(--color-danger);
  border-radius: var(--radius-sm);
  transition: all 0.2s ease;
}

.batch-delete-btn:hover {
  color: var(--text-inverse);
  background-color: var(--color-danger);
  border-color: var(--color-danger);
}

.batch-delete-btn:active {
  transform: translateY(1px);
}

.batch-delete-btn:disabled {
  /* audit-text-contrast: exempt .batch-delete-btn:disabled 为**真禁用**控件，按 WCAG 1.4.3 对 inactive component 的豁免；**「无数据占位符」不适用本豁免**（那是信息，须用 --text-tertiary-ink）。登记见 docs/spec/tech-debt.md（#1599） */
  color: var(--text-disabled);
  cursor: not-allowed;
  border-color: var(--text-disabled);
  opacity: 0.5;
}

.batch-delete-btn:disabled:hover {
  /* audit-text-contrast: exempt .batch-delete-btn:disabled:hover 为**真禁用**控件，按 WCAG 1.4.3 对 inactive component 的豁免；**「无数据占位符」不适用本豁免**（那是信息，须用 --text-tertiary-ink）。登记见 docs/spec/tech-debt.md（#1599） */
  color: var(--text-disabled);
  background-color: transparent;
}
</style>
