<!--
  单条对话消息。三态渲染：
  - clarify / 降级：纯文本；
  - result（#1712 结构化）：结论加粗置顶 / 明细文本 / 行级盈亏表（涨红跌绿）/ 风险提示弱化，
    blocks 缺失（后端契约漂移降级）回退纯文本，两态互斥；
  - error：服务提示。
  另带 `pending` 变体（思考中）——它复用 `.msg*` 样式，故不做成独立组件。

  2026-11 改版（去掉「demo 感」的关键一步）：
  - **助手回复不再套气泡**。旧版每条助手消息都是「头像 + 角色名 + 灰底圆角气泡」，
    一条结构化回答被塞进气泡 78% 宽度里，表格挤成豆腐块——读起来像聊天插件截图，
    而不像一份查数结果。现在助手侧是无框的「答案块」占满消息列，表格拿到整列宽度。
  - **只有用户发言是气泡**（品牌色、右对齐）：对话里唯一的「人」的痕迹，视觉重心也就落在提问上。
  - 角色标签只在助手侧保留一个 20px 徽标行（它是「这堆数字是机器查的」的唯一提示），
    用户侧不重复「我」。
-->
<template>
  <div class="msg" :class="rootClass">
    <div v-if="headLabel" class="msg__head">
      <span class="msg__avatar" :class="avatarClass">
        <el-icon>
          <component :is="icon" />
        </el-icon>
      </span>
      <span class="msg__role">{{ headLabel }}</span>
    </div>

    <!-- 思考态只有一行提示：停止动作收口到输入区复合按钮（#1714 UI 复核） -->
    <div v-if="pending" class="msg__bubble msg__bubble--pending">分析中</div>

    <template v-else-if="message">
      <!-- 思考过程（#3518）：默认折叠，排在正文之上（时间顺序即思考在前）。
           streaming 由「正文/块是否已到」推断——turn 一到就定格，不必多传一层 prop。 -->
      <AgentThinkingPanel
        v-if="message.thinking"
        :text="message.thinking"
        :streaming="!message.blocks?.length && !message.content"
      />
      <!-- 结构化块（#1712）：结论 / 明细 / 行级表格 / 风险提示。
           流式中间态（D144）下 blocks 已有内容但正文尚未定稿，
           此时**不**再渲染下面的纯文本气泡（正文是空的，会多出一个空气泡）。 -->
      <div
        v-if="message.blocks?.length"
        class="msg__bubble msg__bubble--structured"
      >
        <template v-for="(b, bi) in message.blocks" :key="bi">
          <div v-if="b.type === 'table'" class="msg__table-wrap">
            <table class="msg__table">
              <thead>
                <tr>
                  <th v-for="col in b.columns" :key="col.key">
                    {{ col.label }}
                  </th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(row, ri) in b.rows" :key="ri">
                  <td
                    v-for="col in b.columns"
                    :key="col.key"
                    :class="cellClass(row[col.key], col.kind)"
                  >
                    {{ formatCell(row[col.key]) }}
                  </td>
                </tr>
              </tbody>
            </table>
            <p v-if="b.truncated" class="msg__table-note">仅展示前 50 行</p>
          </div>
          <p v-else class="msg__block" :class="`msg__block--${b.type}`">
            {{ b.text }}
          </p>
        </template>
      </div>
      <div v-else-if="message.content" class="msg__bubble">
        {{ message.content }}
      </div>

      <AgentMessageMetrics v-if="message.data" :data="message.data" />

      <!-- 用量小字（#3759）：本轮 + 本次会话；无数据时整条不渲染（不显示 0） -->
      <AgentMessageUsage
        v-if="message.usage"
        :usage="message.usage"
        :session-tokens="message.sessionTokens"
      />

      <!-- 底部组合（#3757 复制 / #3758 赞踩 / #3760 历史回答 + 重新生成）：
           空消息不摆一排点不动的按钮；思考态在 v-else 分支外 -->
      <AgentMessageFooter
        v-if="hasFooter"
        :message="message"
        :regeneratable="regeneratable"
        :disabled="busy"
        :message-id="message.id"
        :session-id="sessionId"
        :feedbackable="feedbackable"
        @regenerate="emit('regenerate')"
      />
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { MagicStick, WarningFilled } from "@element-plus/icons-vue";
import { cellClass, formatCell, roleLabel } from "../agentChatFormat";
import type { ChatMessage } from "../agentChatFormat";
import AgentMessageFooter from "./AgentMessageFooter.vue";
import AgentMessageMetrics from "./AgentMessageMetrics.vue";
import AgentMessageUsage from "./AgentMessageUsage.vue";
import AgentThinkingPanel from "./AgentThinkingPanel.vue";

defineOptions({ name: "AgentMessageItem" });

const props = withDefaults(
  defineProps<{
    /** 要渲染的消息；`pending` 为 true 时可省略 */
    message?: ChatMessage | null;
    /** 思考中（与消息共用 .msg* 样式，故同组件不同变体） */
    pending?: boolean;
    /** 是否展示「重新生成」（#3760：仅最后一条 assistant 消息） */
    regeneratable?: boolean;
    /** 有一轮在跑（#3760）：重新生成按钮禁用——思考中点了没意义 */
    busy?: boolean;
    /** 所属会话 id（#3758）：反馈提交要带它做归属校验；未落库前可为空 */
    sessionId?: string | null;
  }>(),
  {
    message: null,
    pending: false,
    regeneratable: false,
    busy: false,
    sessionId: null
  }
);

const emit = defineEmits<{ (e: "regenerate"): void }>();

/** 思考态在语义上属于助手一方（角色标签 / 头像都按 assistant 走） */
const role = computed<ChatMessage["role"]>(
  () => props.message?.role ?? "assistant"
);

/** 根类名：pending 保留独立类名（与拆分前 DOM 逐字一致） */
const rootClass = computed(() =>
  props.pending ? "msg--pending" : `msg--${role.value}`
);

/** 思考态头像不带修饰类（原实现如此）；错误态换成警示色 */
const avatarClass = computed(() =>
  props.pending ? "" : `msg__avatar--${role.value}`
);

const headLabel = computed(() =>
  props.pending ? "账本精灵" : roleLabel(role.value)
);

const icon = computed(() =>
  role.value === "error" ? WarningFilled : MagicStick
);

/** 赞踩只对 assistant 消息给出：问「答得好不好」，提问与错误气泡不在评价范围 */
const feedbackable = computed(() => props.message?.role === "assistant");

/** 底部组合（历史回答 + 动作条）是否出现：空消息不摆一排点不动的按钮 */
const hasFooter = computed(() => {
  const m = props.message;
  return (
    !!m &&
    !!(
      m.content ||
      m.blocks?.length ||
      m.variants?.length ||
      feedbackable.value
    )
  );
});
</script>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

.msg {
  display: flex;
  flex-direction: column;
  gap: 4px;
  width: 100%;
  margin-bottom: var(--space-5);
}

/* 用户：气泡右对齐，收窄行宽（提问短，不需要整列） */
.msg--user {
  align-items: flex-end;

  .msg__bubble {
    max-width: 78%;
    color: var(--text-inverse);
    background-color: var(--brand-solid);
    border-color: transparent;
    border-radius: var(--radius-lg) var(--radius-lg) var(--radius-sm)
      var(--radius-lg);
  }
}

.msg--assistant,
.msg--pending,
.msg--error {
  align-items: flex-start;
}

/* 助手答案块：无框、占满消息列——结构化表格才有地方铺开 */
.msg--assistant .msg__bubble {
  max-width: 100%;
  padding: 0;
  background: none;
  border: 0;
}

.msg__head {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  height: 20px;
}

.msg__avatar {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  font-size: var(--text-label);
  color: var(--brand-700);
  background-color: var(--brand-100);
  border-radius: 50%;
}

.msg__avatar--error {
  color: var(--color-danger-ink);
  background-color: var(--color-danger-10);
}

.msg__role {
  font-size: var(--text-label);
  color: var(--text-tertiary);
}

.msg--error .msg__role {
  color: var(--color-danger);
}

.msg__bubble {
  max-width: 100%;
  padding: var(--space-3) var(--space-compact);
  font-size: var(--text-body);
  line-height: 1.75;
  color: var(--text-primary);
  overflow-wrap: break-word;
  white-space: pre-wrap;
  background-color: var(--bg-soft);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-lg);
}

.msg--error .msg__bubble {
  border-color: var(--color-danger);
}

.msg__bubble--pending {
  padding: 4px 10px;
  font-size: var(--text-small);
  color: var(--text-tertiary);
  background-color: var(--bg-soft);
  border-radius: var(--radius-pill);

  // 三个动态省略号点，不用 Emoji；宽度恒定 1.5em（动画只改 clip-path 不触发布局），
  // 否则 width 动画每步 reflow，气泡在思考期间反复变宽变窄（#1311 讨论期发现的抖动）
  &::after {
    display: inline-block;
    width: 1.5em;
    overflow: hidden;
    vertical-align: bottom;
    content: "...";
    animation: chat-ellipsis 1.2s steps(4, end) infinite;
  }
}

// —— 结构化块（#1712）：结论加粗 / 明细文本 / 行级盈亏表 / 风险提示弱化 ——
.msg__bubble--structured {
  min-width: 0;

  // 块间间距（文本块 / 表格任意相邻组合），首块不加顶部外边距
  .msg__block + .msg__block,
  .msg__block + .msg__table-wrap,
  .msg__table-wrap + .msg__block {
    margin-top: var(--space-3);
  }
}

.msg__block {
  margin: 0;
  color: var(--text-primary);
}

.msg__block--summary {
  font-weight: 600;
}

.msg__block--risk {
  font-size: var(--text-small);
  color: var(--text-tertiary);
}

/* 表格自带卡片：与正文区分开，横向可滚（窄屏 8 列时不撑破消息列） */
.msg__table-wrap {
  padding: 4px var(--space-3) var(--space-2);
  overflow-x: auto;
  background-color: var(--bg-card);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
}

.msg__table {
  width: 100%;
  font-size: var(--text-small);
  border-collapse: collapse;

  th,
  td {
    padding: 6px 10px;
    text-align: right;
    white-space: nowrap;
  }

  th {
    font-weight: 500;
    color: var(--text-tertiary);
    border-bottom: 1px solid var(--border-default);
  }

  td {
    font-variant-numeric: tabular-nums;
    color: var(--text-primary);
    border-bottom: 1px solid var(--border-subtle);
  }

  tbody tr:last-child td {
    border-bottom: 0;
  }

  th:first-child,
  td:first-child {
    /* 首列（名称 / 标的）横向滚动时钉住（2026-12-19）。
       为什么只钉首列、不做 sticky 表头：`.msg__table-wrap` 有 `overflow-x: auto`，
       在 CSS 里一个轴设 auto 会让另一个轴也计算成 auto——于是 wrap 成了**双向**
       滚动容器，表头的 `position: sticky; top: 0` 相对它定位，而它自己不纵向滚动，
       永远不动。要救表头就得放弃横向滚动容器，代价更大，不做。
       横向才是真实痛点：列多时整表必须横滑，滑走首列后就认不出哪行是哪只标的。
       背景色必须不透明：贴住的单元格下面有正在滑过的内容。
       本处首列横向钉住（left:0），非表头纵向吸顶（top:0）。
       sticky-table-allow：guard_sticky_table 拦的表头 sticky 被 overflow-x 截断失效与本处无关。 */
    position: sticky;
    left: 0;
    z-index: 1;
    padding-left: 0;
    text-align: left;
    background-color: var(--bg-card);
  }

  th:last-child,
  td:last-child {
    padding-right: 0;
  }
}

// 涨红跌绿：文字级 token（浅 / 暗色各自保证对比度），仅行级 pnl 列使用
.msg__cell--rise {
  color: var(--color-rise-ink);
}

.msg__cell--fall {
  color: var(--color-fall-ink);
}

.msg__table-note {
  margin: var(--space-2) 0 0;
  font-size: var(--text-label);
  color: var(--text-tertiary);
}

@keyframes chat-ellipsis {
  0% {
    clip-path: inset(0 100% 0 0);
  }

  100% {
    clip-path: inset(0 0 0 0);
  }
}

@include bp.below("md") {
  .msg--user .msg__bubble {
    max-width: 88%;
  }
}
</style>
