<!--
  底部输入 dock：单行是一个胶囊装下全部；多行切两行卡片（见 styles/_composer.scss）。
  刻意设计：发送/停止同一按钮、思考中不锁输入框、深度思考是二态开关（D168，
  详见 ../agentThinking.ts）；上方浮现区（#3744）由独立组件复用抽屉同一 ask 路径。
-->
<template>
  <div class="chat-dock">
    <!-- 内容与消息列同宽同轴：dock 底色满宽，输入框与消息列共用栅格 -->
    <div class="chat-dock__inner">
      <!-- 状态文案只在「进行中 / 刚被停止」时出现 -->
      <p v-if="statusText" class="chat-dock__status" role="status">
        {{ statusText }}
      </p>

      <!-- 输入时浮现的相关能力（#3744）：点击走与抽屉/空态同一条 ask 路径 -->
      <AgentCapabilitySuggestions
        v-if="suggestions.length > 0"
        :suggestions="suggestions"
        @ask="(question, key) => emit('ask', question, key)"
      />

      <!-- 唯一的形状：胶囊。内部从左到右 = 能力 / 开关 / 输入 / 模型 / 发送（2026-12-20 模型移到发送侧） -->
      <div
        class="chat-input-pill"
        :class="{ 'chat-input-pill--multiline': multiline }"
      >
        <button
          type="button"
          class="chat-cap-btn"
          title="浏览全部能力"
          aria-label="浏览全部能力"
          @click="emit('open-capabilities')"
        >
          <el-icon class="chat-cap-btn__icon" aria-hidden="true">
            <Grid />
          </el-icon>
          能力
        </button>

        <button
          type="button"
          class="chat-thinking"
          :class="{ 'is-on': deep }"
          :aria-pressed="deep"
          :title="deepThinkingHint(deep)"
          @click="toggleDeep"
        >
          <el-icon class="chat-thinking__icon" aria-hidden="true">
            <MagicStick />
          </el-icon>
          深度思考
        </button>

        <el-input
          ref="taRef"
          v-model="model"
          class="chat-input-field"
          type="textarea"
          :rows="1"
          :autosize="{ minRows: 1, maxRows: 8 }"
          placeholder="问持仓、收益或交易，Enter 发送，Shift+Enter 换行"
          aria-label="向账本精灵提问"
          @keydown="onKeydown"
        />

        <!-- 模型选择器贴发送按钮放右侧（2026-12-20「别都堆左边」）：
             flex 里输入 flex:1 吃中间；多行卡片里它自动落 gap 格（send 左侧）。 -->
        <AgentModelSelect
          :selection="modelSelection"
          :current-label="modelLabel"
          :catalog="modelCatalog"
          :load-error="modelLoadError"
          :saving="modelSaving"
          @select="p => emit('select-model', p)"
          @open-settings="emit('open-model-settings')"
        />

        <el-button
          type="primary"
          circle
          class="chat-send"
          :aria-label="pending ? '停止' : '发送'"
          :title="
            pending ? '停止分析（Esc）' : '发送（Enter，Shift+Enter 换行）'
          "
          :disabled="sendDisabled"
          @click="onSendClick"
        >
          <span
            v-if="pending"
            class="chat-send__stop-glyph"
            aria-hidden="true"
          />
          <el-icon v-else><ArrowUp /></el-icon>
        </el-button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from "vue";
import { ArrowUp, Grid, MagicStick } from "@element-plus/icons-vue";
import type { AgentCapability } from "@/api/agent";
import type {
  AgentModelSelection,
  AgentModelSelectionPayload,
  AgentModelsCatalog
} from "@/api/agentLlm";
import AgentCapabilitySuggestions from "./AgentCapabilitySuggestions.vue";
import AgentModelSelect from "./AgentModelSelect.vue";
import { deepThinkingHint } from "../agentThinking";
import { useComposerMultiline } from "../useComposerMultiline";
import { useComposerLimit } from "../composerLimit";

defineOptions({ name: "AgentComposer" });

const model = defineModel<string>({ required: true });
/** 本轮是否开启深度思考（D168）：v-model:deep-thinking，逐轮生效 */
const deep = defineModel<boolean>("deepThinking", { required: true });

const props = defineProps<{
  /** 思考中：复合按钮换成停止态 */
  pending: boolean;
  /** 复合按钮是否不可点（空闲=输入为空；思考中=abort 收尾间隙防连点） */
  sendDisabled: boolean;
  /** 状态一句话（空闲时为空串 = 不渲染这一行） */
  statusText: string;
  /** 输入时浮现的相关能力（#3744，已防抖/去重/限流） */
  suggestions: readonly AgentCapability[];
  modelSelection: AgentModelSelection;
  modelLabel: string;
  modelCatalog: AgentModelsCatalog | null;
  modelLoadError?: string;
  modelSaving?: boolean;
}>();

const emit = defineEmits<{
  /** 发送输入框里的内容（父层负责清空输入并真正发请求） */
  (e: "submit"): void;
  /** 停止当前分析 */
  (e: "stop"): void;
  /** 打开能力目录抽屉 */
  (e: "open-capabilities"): void;
  /** 浮现能力 chip 点选（与抽屉/空态同一 ask 路径，question 已参数齐全） */
  (e: "ask", question: string, key: string): void;
  (e: "select-model", payload: AgentModelSelectionPayload): void;
  (e: "open-model-settings"): void;
}>();

const taRef = ref<{
  focus: () => void;
  textarea?: HTMLTextAreaElement;
} | null>(null);

/** 多行时切成两行卡片（逻辑见 useComposerMultiline）：单行仍是 44px 胶囊 */
const { multiline } = useComposerMultiline(model, taRef);

useComposerLimit(model); // 单轮提问上限：超限就地截断 + 提示一次（见 composerLimit）

/** 切换开关：只改本轮档位，不动输入框内容（不给按钮加 :active 位移，避免与 chip 抢焦点） */
function toggleDeep(): void {
  deep.value = !deep.value;
}

function onKeydown(e: KeyboardEvent): void {
  // 思考中 Esc = 停止（与按钮 title 提示一致）：textarea 里 Esc 无默认行为，不抢任何输入
  if (e.key === "Escape" && props.pending) {
    e.preventDefault();
    emit("stop");
    return;
  }
  if (e.key !== "Enter" || e.shiftKey) return;
  // 中文输入法组词期间的 Enter 是确认候选词，不能当发送
  if (e.isComposing) return;
  e.preventDefault();
  emit("submit");
}

/** 复合按钮点击：一按钮两态——思考中点是停止，空闲才是发送 */
function onSendClick(): void {
  if (props.pending) {
    emit("stop");
    return;
  }
  emit("submit");
}

/** 供父层在一轮结束后把焦点还给输入框（原实现写在 send 的 finally 里） */
function focus(): void {
  taRef.value?.focus();
}

defineExpose({ focus });
</script>

<style lang="scss" scoped>
@use "./../styles/composer";

/* 输入 dock：贴底常驻；底色必须不透明（--bg-surface），避免消息透过。
   ⚠️ 本页在 FAB 隐藏清单内（/agent），不预留 --layout-fab-safe。 */
.chat-dock {
  position: sticky;
  bottom: 0;
  z-index: 1;
  display: flex;
  flex: 0 0 auto;
  flex-direction: column;
  padding: var(--space-3) 0 var(--space-standard);
  background-color: var(--bg-surface);
  border-top: 1px solid var(--border-subtle);
}

.chat-dock__inner {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  width: 100%;
  max-width: var(--agent-col-w, 880px);
  margin: 0 auto;
}

.chat-dock__status {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary);
}

/* 胶囊即整行：44px = 1(边框) + 5(padding) + 32(内容) + 5(padding) + 1(边框)。
   padding 必须算上 1px 边框，否则 e2e「输入胶囊 44」判据会红。 */
.chat-input-pill {
  /* 输入框自身的底色 / 边框 / 焦点环全部让位（透明），
     焦点表达完全交给下面的 `:has(textarea:focus)` —— 这样整块只有一个环。
     视觉参数走 element-plus.scss「输入基线」的 --input-* 令牌，不再 :deep。 */
  --input-bg: transparent;
  --input-border-color: transparent;
  --input-radius: 0;
  --input-textarea-padding: 5px 2px; // 单行 21+10=31px ≈ 内容区 32px：字与工具条同轴
  --input-textarea-resize: none;

  /* hover 的内层描边由下方 `.chat-input-field` 掐掉（不在这一层写，原因同
     --input-focus-shadow：自定义属性在声明处替换，写在这里胶囊读到的也会是 transparent）。
     胶囊的 hover 反馈直接读**全局令牌** --input-hover-border-color —— 与全站表单
     同一个表达式，颜色只在基线里定义一次（D169）。 */
  display: flex;
  gap: 6px;
  align-items: flex-end;
  min-height: 44px;
  padding: 5px;
  background-color: var(--bg-card);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-pill);
  transition:
    border-color 0.15s ease,
    box-shadow 0.15s ease;

  /* hover 只在胶囊自己的边框上做；颜色读全局 --input-hover-border-color（D169）。
     ⚠️ 必须 :not(:has(textarea:focus))，否则焦点态被 hover 边色覆盖。 */
  &:hover:not(:has(textarea:focus)) {
    border-color: var(--input-hover-border-color);
  }

  /* 焦点样式**只画一次**：border 让位给焦点环（透明），只留干净的一环。
     内部 textarea 的静态描边 / :focus 描边由上面的令牌清空，
     否则 EP 的 `0 0 0 1px … inset` 会在胶囊里再描一圈（「很奇怪的外圈」根因）。

     ⚠️ 用 `:has(textarea:focus)` 而不是 `:focus-within`（2026-12 实测对比）：
     `:focus-within` 在**点开关 / 点发送按钮**时也成立（按钮拿到焦点），于是整颗胶囊
     在「只是切了个档」的瞬间被套上一圈品牌实环，看图像输入框报错。改成盯 textarea，
     环只在「光标真在输入框里」时出现；键盘 Tab 到开关时开关自己有 :focus-visible
     描边（下方 .chat-thinking），不会失去焦点指示。

     环本身取**输入基线**的 `--input-focus-shadow`（1px 品牌内描边 + 3px 12% 柔光），
     不用 `--focus-ring`（0 0 0 2px gap + 4px 实环）：胶囊就是一个 880px 宽的输入框，
     4px 实环在这个体量上等于给整行套一圈红框——正是 design.md「输入框基线契约」
     （`frontend/src/style/element-plus.scss`，源 #1815）要治的「描边好几层」。 */
  &:has(textarea:focus) {
    border-color: transparent;
    box-shadow: var(--input-focus-shadow);
  }
}

/* 能力目录入口：与深度思考同一套紧凑按钮语言；只读按钮，纯打开抽屉 */
.chat-cap-btn {
  display: inline-flex;
  flex: 0 0 auto;
  gap: 4px;
  align-items: center;
  height: 32px;
  padding: 0 10px;
  font-size: var(--text-label);
  color: var(--text-secondary);
  white-space: nowrap;
  cursor: pointer;
  background-color: transparent;
  border: 1px solid transparent;
  border-radius: var(--radius-button);
  transition:
    background-color 0.15s ease,
    color 0.15s ease;

  &:hover {
    color: var(--text-primary);
    background-color: var(--bg-hover);
  }

  &:focus-visible {
    outline: 2px solid var(--brand-800);
    outline-offset: 1px;
  }
}

.chat-cap-btn__icon {
  font-size: var(--text-label);
}

/* 深度思考开关：软按钮语义（与 watchlist QuickTypePills 的 .quick-pill 同一套语言，
   选中态填充），高度 32px 以放进 44px 的输入胶囊（44 = 1+5+32+5+1）。
   关态 = 空心（无底色、次要文字），开态 = 品牌浅底 + 深品牌文字。
   ⚠️ 开态文字取 --brand-900（实测 #A52E1C on #FEEDE8 = 6.2:1；暗色 #E87A66 on
   #3D1C17 = 5.4:1）而不是 --brand-700（浅色下 ≈3.7:1，13px 文字不达 AA）——
   .quick-pill 用的是后者，属存量待修，不在此处扩散。 */
.chat-thinking {
  display: inline-flex;
  flex: 0 0 auto;
  gap: 4px;
  align-items: center;
  height: 32px;
  padding: 0 10px;
  font-size: var(--text-label);
  color: var(--text-secondary);
  white-space: nowrap;
  cursor: pointer;
  background-color: transparent;
  border: 1px solid transparent;
  border-radius: var(--radius-pill);
  transition:
    background-color 0.15s ease,
    color 0.15s ease,
    border-color 0.15s ease;

  &:hover {
    background-color: var(--bg-hover);
  }

  /* 键盘可达：胶囊的环只在「光标在输入框里」时出现（见上方 :has），
     这里用 outline 给开关自己一圈，保证「焦点在开关上」不被漏掉 */
  &:focus-visible {
    outline: 2px solid var(--brand-800);
    outline-offset: 1px;
  }

  &.is-on {
    color: var(--brand-900);
    background-color: var(--brand-100);
    border-color: var(--brand-400);

    &:hover {
      background-color: var(--brand-200);
    }
  }
}

/* 图标与文字同档（--text-label 13px）：裸 font-size 被 stylelint 拦，
   而 12px 也没有对应令牌——13px 的图标在 13px 文字旁正是期望的比例 */
.chat-thinking__icon {
  font-size: var(--text-label);
}

/* 输入区吃满中间剩余宽度；min-width: 0 是 flex 子项默认 auto 的必需补丁，
   否则长 placeholder / 长文本会把胶囊撑破（同 .agent-rail 的坑）。

   ⚠️ `--input-focus-shadow: none` 与 `--input-hover-border-color: transparent`
   **都写在字段上、不写在胶囊上**（2026-12 实测）：自定义属性在声明处就完成替换，
   写在外层会让胶囊自己读到的值也变成 none / transparent（`box-shadow: var(...)`
   直接失效、hover 边也不亮）。写在字段上只掐掉内部 textarea 自己那一圈
   （EP 的 `.el-textarea__inner:focus` / hover 内描边），胶囊仍能读到 `:root`
   基线的柔光环与 hover 边——样式全页仍只有一个来源。 */
.chat-input-field {
  --input-focus-shadow: none;
  --input-hover-border-color: transparent;

  flex: 1;
  min-width: 0;
}

.chat-send {
  flex: 0 0 auto;
  width: 32px;
  height: 32px;
  // 主按钮物理反馈（design.md「按钮物理反馈」）：按下有「被吸进去」的手感。
  // 发送 / 停止两态共用同一按钮：只换图标，不换底色、不换尺寸、不换位置
  &:active {
    transform: translateY(1px);
  }
}
</style>
