<!--
  账本精灵对话页（2026-11 布局重构）。

  ## 这一版解决什么
  上一版是「页头 + 会浮起来的折叠历史卡 + 居中 hero + 贴底 dock」，实测有四个问题：
  1. **最新回复根本看不见**：`scrollChat()` 写的是 `.chat-list` 的 scrollTop，而那是
     `overflow: visible` 的非滚动元素（#1714 改成页面级滚动时漏迁）——写进去无效。
     实测连问 3 轮后最后一条答案底部在 1404px、dock 顶部在 776px，用户必须自己往下拖。
     现在滚到底用 `bottomRef.scrollIntoView()`（让浏览器自己找滚动祖先，不再假设某层能滚）。
     ⚠️ 2026-11 回退「消息区内部滚动」：内部滚动 = 把滚动私有化，只要外层 el-scrollbar
     还有内容流里的兄弟（页脚 / 对账横幅），就会多出第二条滚动条，且贴底输入区被顶出
     折线。现在回到 design.md 的单一滚动：页面自己滚、dock 用 sticky 贴底。
  2. **空态是营销海报 + 两个重复入口**：大标语「你未曾留意的账 / 账本精灵全部记清」，
     下面 3 个示例块，输入区又挂 3 个同义 chips。现在空态是 8 项能力目录（点即问），
     输入区只留输入框。
  3. **会话列与输入区不等宽**：消息列 820px 居中、dock 满宽，中间大片空白，表格被挤进
     气泡 78% 宽度里。现在消息列吃满可用宽度（上限 760px），结构化块可占满整列。
  4. **历史栏是浮起来的浅蓝卡片**：用的是旧配色族（--bg-muted / --border-light），
     与暖色页面不是一套语言，展开时还把会话列整体右移。现在它是**常驻左栏**
     （≥lg，可收起并记住），窄屏改为抽屉，两者共用同一个 SessionHistory。

  ## 职责划分（勿把状态机搬回本文件）
  - 会话状态机（发送/停止/回放/新对话）→ useAgentChat.ts
  - 消息渲染 → components/AgentMessageItem.vue
  - 空态能力目录 → components/AgentHero.vue
  - 输入 dock → components/AgentComposer.vue
-->
<template>
  <div
    class="agent-page"
    :class="{
      'agent-page--solo': isWide && railCollapsed,
      'agent-page--wide': contentWide
    }"
  >
    <div class="agent-body">
      <!-- 常驻左栏（≥lg）：新对话 + 历史会话。
           v-if 而不只是 CSS 隐藏：窄屏挂载会白拉一次会话列表（见 useMediaQuery 注释）;
           收起同理——收起后不占宽度、节点不存在，也就不占 Tab 序（宽度归零的
           写法会把一串按钮留在键盘可达范围内，是更糟的可用性）。 -->
      <aside
        v-if="isWide && !railCollapsed"
        id="agent-session-panel"
        class="agent-rail"
        aria-label="会话导航"
      >
        <div class="agent-rail__inner">
          <!-- 无对话可清空时不渲染（不是禁用）：首屏一个灰着的「新对话」像坏掉的输入框 -->
          <el-button
            v-if="messages.length > 0 || pending"
            class="agent-rail__new"
            @click="resetSession"
          >
            <el-icon><Plus /></el-icon>
            新对话
          </el-button>
          <SessionHistory
            :active-session-id="sessionId"
            :refresh-token="historyRefreshToken"
            :busy-session-ids="busySessionIds"
            :unread-session-ids="unreadSessionIds"
            @select="switchSession"
            @deleted="onSessionDeleted"
          />
        </div>
      </aside>

      <section class="chat-main">
        <!-- 页头与消息列同轴（2026-12）：页头原先挂在页面根节点、横跨「会话栏 +
             对话列」两块，宽屏时标题在会话栏上方、对话却居中到右边，两条竖线错开
             最多 300px。移进对话列后标题 / 副标题 / 页头操作与消息、输入区共用同一条
             左边缘。会话栏因此从页头顶行开始，与标题同高（不再悬在页头下方）。 -->
        <div class="chat-column">
          <PageHeaderBar
            class="agent-page__header"
            title="账本精灵"
            subtitle="持仓、收益与交易流水"
          >
            <template #action>
              <!-- 页头两个动作已下沉到 AgentHeaderActions（会话记录 + 新对话）：
                   「会话记录」一个按钮两种语义（宽屏收/展左栏、窄屏开抽屉），
                   可发现性设计与 aria 说明都在该组件头注释里。 -->
              <AgentHeaderActions
                :is-wide="isWide"
                :rail-collapsed="railCollapsed"
                :history-open="historyOpen"
                :show-new="showHeaderNew"
                @toggle-history="onHistoryToggle"
                @new-session="resetSession"
              />
            </template>
          </PageHeaderBar>

          <!-- 有对话时消息贴底（justify-content: flex-end）：只有一两轮时消息紧邻
               输入区，而不是悬在页面上半部、与输入框隔着一整屏空白。空态（能力
               目录）不贴底——空态是一屏内容，应当从标题下方开始读。 -->
          <button
            v-if="unreadNotice"
            type="button"
            class="agent-unread-notice"
            @click="onUnreadClick(unreadNotice.sessionId)"
          >
            《{{ unreadNotice.title }}》有新回答，点击查看
          </button>

          <div
            ref="listRef"
            class="chat-list"
            :class="{ 'chat-list--filled': messages.length > 0 || pending }"
          >
            <div class="chat-stream">
              <AgentHero
                v-if="messages.length === 0 && !pending"
                :capabilities="capabilities"
                :group-labels="groupLabels"
                @ask="onAsk"
              />

              <AgentMessageItem
                v-for="m in messages"
                :key="m.id"
                :message="m"
                :session-id="sessionId"
                :regeneratable="m.id === lastAssistantId && !!m.serverId"
                :busy="pending"
                @regenerate="regenerate"
              />

              <!-- 「分析中」气泡只在**还没拿到任何内容**时显示（D144）：
                   块级流式下结论块先到，此时再挂一个「分析中」会让用户以为
                   已给出的那段是中间态而不是答案。 -->
              <AgentMessageItem v-if="pending && !streaming" pending />

              <!-- 历史回放的决策时间轴（D176）：只在打开历史会话且后端有 trace 时出现 -->
              <AgentTracePanel v-if="traceRows.length" :rows="traceRows" />

              <!-- 滚动锚点：新内容进来后滚到这里（浏览器自己找滚动祖先） -->
              <div ref="bottomRef" class="chat-bottom" aria-hidden="true" />
            </div>
          </div>

          <AgentComposer
            ref="composerRef"
            v-model="input"
            v-model:deep-thinking="deepThinking"
            :pending="pending"
            :send-disabled="sendDisabled"
            :status-text="statusText"
            :suggestions="suggestions"
            :model-selection="modelSelection"
            :model-label="modelLabel"
            :model-catalog="modelCatalog"
            :model-load-error="modelLoadError"
            :model-saving="modelSaving"
            @submit="onSubmit"
            @stop="stopPending"
            @open-capabilities="capabilitiesOpen = true"
            @ask="onAsk"
            @select-model="onModelSelect"
            @open-model-settings="onOpenModelSettings"
          />
        </div>
      </section>
    </div>

    <!-- 窄屏历史：抽屉，内容用 v-if 只在打开时挂载（不打开就不发列表请求） -->
    <el-drawer
      v-model="historyOpen"
      title="会话记录"
      direction="rtl"
      size="320px"
      class="agent-drawer"
    >
      <SessionHistory
        v-if="historyOpen"
        :active-session-id="sessionId"
        :refresh-token="historyRefreshToken"
        :busy-session-ids="busySessionIds"
        :unread-session-ids="unreadSessionIds"
        @select="onDrawerSelect"
        @deleted="onSessionDeleted"
      />
    </el-drawer>

    <!-- 能力目录抽屉：常驻入口，随时浏览全部能力、点选即问（#3743） -->
    <AgentCapabilityDrawer
      v-model:open="capabilitiesOpen"
      :capabilities="capabilities"
      :group-labels="groupLabels"
      @ask="onAsk"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onActivated, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { Plus } from "@element-plus/icons-vue";
import { ElMessage } from "element-plus";
import PageHeaderBar from "@/components/PageHeaderBar/index.vue";
import AgentHeaderActions from "./components/AgentHeaderActions.vue";
import SessionHistory from "./components/SessionHistory.vue";
import AgentComposer from "./components/AgentComposer.vue";
import AgentHero from "./components/AgentHero.vue";
import AgentCapabilityDrawer from "./components/AgentCapabilityDrawer.vue";
import AgentMessageItem from "./components/AgentMessageItem.vue";
import AgentTracePanel from "./components/AgentTracePanel.vue";
import { useCapabilities } from "./useCapabilities";
import { useCapabilitySuggestions } from "./useCapabilitySuggestions";
import { useAgentChat } from "./useAgentChat";
import { useAgentModels } from "./useAgentModels";
import type { AgentModelSelectionPayload } from "@/api/agentLlm";
import { useAgentRail } from "./useAgentRail";
import { useMediaQuery } from "@/composables/useMediaQuery";
import {
  agentAskHint,
  agentAskPrefill,
  parseAgentAskQuery
} from "@/utils/agentAsk";

defineOptions({ name: "AgentChat" });

/** 能力目录：后端单一真源（#3743），空态与抽屉共用；加载失败降级为空不白屏 */
const { capabilities, groupLabels } = useCapabilities();
/** 能力抽屉开合：输入框「能力」按钮打开，点选能力后关闭 */
const capabilitiesOpen = ref(false);

const {
  messages,
  input,
  pending,
  sessionId,
  traceRows,
  historyOpen,
  historyRefreshToken,
  listRef,
  bottomRef,
  sendDisabled,
  statusText,
  deepThinking,
  streaming,
  send,
  stopPending,
  regenerate,
  lastAssistantId,
  switchSession,
  resetSession,
  unreadSessionIds,
  unreadNotice,
  busySessionIds,
  forgetSession
} = useAgentChat();

const {
  catalog: modelCatalog,
  saving: modelSaving,
  loadError: modelLoadError,
  selection: modelSelection,
  currentLabel: modelLabel,
  load: loadModels,
  select: selectModel
} = useAgentModels();

/** 输入时浮现能力（#3744）：复用真源清单，防抖+匹配+去重，点击走 onAsk */
const { suggestions } = useCapabilitySuggestions(input, capabilities, pending);

const composerRef = ref<InstanceType<typeof AgentComposer> | null>(null);

/** ≥lg 才有常驻左栏（与 _breakpoints.scss 的 lg 同值 64rem） */
const isWide = useMediaQuery("(min-width: 64rem)");

/** ≥2xl(1536px)：宽屏档，对话列与内容岛一起放开上限（见 _layout.scss 的 --agent-col-w） */
const contentWide = useMediaQuery("(min-width: 96rem)");

/** 左栏收/展偏好（随视口自适应、用户点过即锁定）：实现与理由见 useAgentRail。
 *  判据复用 contentWide 而不是另写一条 max-width：两个断点必须同源，否则
 *  「默认收起」与「放开列宽」会在 1535/1536 交界处打架。 */
const { railCollapsed, toggle: toggleRail } = useAgentRail(
  () => !contentWide.value
);

/** 页头「新对话」：有内容可清，且左栏没有自带入口（收起 / 窄屏）时才补位 */
const showHeaderNew = computed(
  () =>
    (messages.value.length > 0 || pending.value) &&
    (!isWide.value || railCollapsed.value)
);

/** 页头「历史」：宽屏 = 收/展左栏；窄屏 = 开抽屉 */
function onHistoryToggle(): void {
  if (isWide.value) {
    toggleRail();
    return;
  }
  historyOpen.value = true;
}

/** 输入框内容发送（父层清空输入后真正发请求，发完把焦点还给输入框） */
async function onSubmit(): Promise<void> {
  await send();
  composerRef.value?.focus();
}

/** 能力目录直达：发出去，但**不清空**用户已经打好的草稿 */
async function onAsk(text: string): Promise<void> {
  await send(text);
  composerRef.value?.focus();
}

/** 抽屉里选历史：回放后必须收起抽屉，否则用户回不到对话本身 */
async function onDrawerSelect(id: string): Promise<void> {
  await switchSession(id);
  historyOpen.value = false;
}

/** 点击未读提示：切回有后台新回答的会话 */
async function onUnreadClick(id: string): Promise<void> {
  await switchSession(id);
  historyOpen.value = false;
}

/**
 * 删除会话后的回落（2026-11）：删掉的正是**当前正在聊的**那一条时，必须把
 * 消息与 sessionId 一起清掉——否则输入框还挂在一条已不存在的会话上，
 * 下一句会先 404、再落回新会话（多一次往返 + 一个错误气泡）。
 *
 * 复用 resetSession 而不是手写清空：它还负责 stopped 提示与历史栏刷新计数。
 * 唯一要保住的是抽屉的开合——用户常常是「连删几条」，删完被弹回对话页很烦。
 */
function onSessionDeleted(id: string): void {
  forgetSession(id);
  if (id !== sessionId.value) return;
  const keepDrawerOpen = historyOpen.value;
  resetSession();
  historyOpen.value = keepDrawerOpen;
}

/**
 * 「问这个」上下文接收（#1764）：持仓 / 自选行入口带来的 query。
 * 只预填输入框、**不自动发送**（不发请求、不烧 token，用户可改再发），
 * 并给一句轻提示说明这句话从哪来。
 *
 * **刻意不摘除 query**：本仓 lay-content 以 fullPath 为 router-view 的 key
 * （lay-content/index.vue），任何 query 改写都会重挂载页面、清空会话消息——
 * 与仓内惯例一致（inventory 的 ?tab= 同样只读不摘）。
 */
const route = useRoute();
const router = useRouter();

function onModelSelect(payload: AgentModelSelectionPayload): void {
  void selectModel(payload);
}

function onOpenModelSettings(): void {
  void router.push("/settings/ai-model");
}

onMounted(() => {
  void loadModels();
  const ctx = parseAgentAskQuery(route.query as Record<string, unknown>);
  if (!ctx) return;
  input.value = agentAskPrefill(ctx);
  ElMessage.info(agentAskHint(ctx));
  // 详情页「问这个」（from=detail + auto=1）：带上下文直接作答，强制 fast
  // 不走深度思考。行内入口（自选 / 持仓）不带 auto，仍只预填、用户可改再发。
  // 不摘 route.query：lay-content 以 fullPath 为 key，摘除会重挂载清空会话。
  if (ctx.autoSend) void send(undefined, "fast");
});

onActivated(() => {
  void loadModels();
});
</script>

<style lang="scss" scoped>
@use "./styles/layout";
</style>
