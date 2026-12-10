<!--
  底部输入 dock：**一个胶囊装下全部**（深度思考开关 + 输入 + 发送/停止）。

  2026-12 改版（用户反馈「一行三种形状很怪异」）：上一版是
  「88×44 圆角 6px 的下拉盒 + 44 高通栏胶囊 + 44 正圆按钮」，一行三种形状、三种圆角、
  两套焦点环，下拉还朝上弹盖住消息区留白。根因不是「少了圆角统一」，而是**档位控件
  被摆在了胶囊外面**：胶囊是「写一句话」的主体，任何外挂控件都会让它看着像表单拼装。
  现在所有控件都进胶囊，形状只剩一个（全圆角），焦点环也只画一次。

  三个刻意的设计（改动前先读 index.vue 的历史注释）：
  1. **发送与停止是同一个按钮**：思考中不发禁用、而是就地换成方块停止态，
     aria-label / title 同步（页面任何时刻只有一个「发送|停止」按钮）；
  2. **思考中不锁输入框**：可以先把下一句打好，本轮结束立刻能发；
  3. **深度思考是开关不是下拉**（D168）：用户这轮只决定「要不要多想一会儿」，
     两态即可表达；「自动（跟随服务端默认）」是运维概念，不该占输入区（详见
     ../agentThinking.ts 的模块注释）。
-->
<template>
  <div class="chat-dock">
    <!-- 内容与消息列同宽同轴：dock 的底色与上边框仍满宽，
         否则输入框会从消息列左边缘再往外伸 80 多像素，看起来像两套栅格 -->
    <div class="chat-dock__inner">
      <!-- 状态文案只在「进行中 / 刚被停止」时出现：空闲时那句「回车发送 · 信息不全会先确认」
           是常驻噪音，快捷键说明留在 placeholder 里即可 -->
      <p v-if="statusText" class="chat-dock__status" role="status">
        {{ statusText }}
      </p>

      <!-- 唯一的形状：胶囊。内部从左到右 = 开关 / 输入 / 发送 -->
      <div class="chat-input-pill">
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
          :autosize="{ minRows: 1, maxRows: 4 }"
          placeholder="问一句账户里的数字，Enter 发送，Shift+Enter 换行"
          aria-label="向账本精灵提问"
          @keydown="onKeydown"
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
import { ArrowUp, MagicStick } from "@element-plus/icons-vue";
import { deepThinkingHint } from "../agentThinking";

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
}>();

const emit = defineEmits<{
  /** 发送输入框里的内容（父层负责清空输入并真正发请求） */
  (e: "submit"): void;
  /** 停止当前分析 */
  (e: "stop"): void;
}>();

const taRef = ref<{
  focus: () => void;
} | null>(null);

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
/* 输入 dock：贴底常驻。
   2026-11 回到「页面级单一滚动」后重新 sticky（此前页面不滚、dock 自然停在列底，
   sticky 无意义）。⚠️ 现在消息会从 dock 下方穿过，底色**必须不透明**，否则字从
   输入框底下透出来。用 --bg-surface：它就是内容区当前主题下的表面色
   （浅色 #faf6f0 = .main-container 的 --bg-warm，暗色 #020409 = .app-main），
   写 --bg-page 或 --bg-warm 都只在一半主题下对（2026-11 双主题实测各切出一条带）。
   只保留 border-top 做分隔，不加阴影（页面上唯一浮层是 FAB）。

   ⚠️ 本页在 FAB 隐藏清单内（constants/fab.ts 的 /agent），故不预留 --layout-fab-safe。
   若将来把它从清单摘掉，必须同时恢复 `padding-right: var(--layout-fab-safe)`，
   否则发送按钮会被 FAB 压住（#1773 实测）。 */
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

/* 胶囊即整行（2026-12 二改）：开关 / 输入 / 发送同处一个容器，
   44px = 1(边框) + 5(padding) + 32(内容) + 5(padding) + 1(边框)。
   三件套底边对齐（align-items: flex-end），多行输入时长高的是胶囊本身，
   开关与发送仍贴底（与主流对话输入区一致）。

   ⚠️ padding 必须算上 1px 边框：原来写 6px 时实测胶囊高 46px（6+6+2+32），
   与拆分前的 44px 差 2px——e2e「输入胶囊 44」的判据会直接红。 */
.chat-input-pill {
  /* 输入框自身的底色 / 边框 / 焦点环全部让位（透明），
     焦点表达完全交给下面的 `:has(textarea:focus)` —— 这样整块只有一个环。
     视觉参数走 element-plus.scss「输入基线」的 --input-* 令牌，不再 :deep。 */
  --input-bg: transparent;
  --input-border-color: transparent;
  --input-radius: 0;
  --input-textarea-padding: 4px 2px;
  --input-textarea-resize: none;

  /* ⚠️ hover 也必须掐掉（2026-12 用户反馈「框线难看」的真凶）：
     输入基线（element-plus.scss:206）给输入框的 hover 反馈是「1px 品牌色内描边」，
     在 46px 高的表单框里是合理的提示，但套进 880px 宽的胶囊后，它被画成
     **一个只包住文字区的直角矩形**，与圆角胶囊打架 —— 实测计算值
     `rgb(246, 153, 136) 0 0 0 1px inset`（= --brand-500），截图上就是一条
     从「深度思考」右侧拉到发送按钮左侧的红线。
     hover 表达统一收到胶囊这一层（下方 :hover），「一个形状只画一次」。 */
  --input-hover-border-color: transparent;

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

  /* hover：只在胶囊**自己的边框**上做（整圈圆角、一根线），不再让内层描第二圈。
     用 40% 品牌色而不是实底品牌色：hover 是「可以点这里」的弱提示，实底
     --brand-500 在 880px 周长上会盖过 focus，层级就倒了（hover 弱 → focus 强）。

     ⚠️ 必须 `:not(:has(textarea:focus))`，不能靠书写顺序：`:hover` 与
     `:has(textarea:focus)` 的特异性同为 (0,2,0)，顺序一变焦点态就被 hover 边色
     覆盖，「border 让位给柔光环」的前提失效，两圈叠一起。 */
  &:hover:not(:has(textarea:focus)) {
    border-color: color-mix(in srgb, var(--brand-500) 40%, transparent);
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

   ⚠️ `--input-focus-shadow: none` **写在字段上、不写在胶囊上**（2026-12 实测）：
   自定义属性在声明处就完成替换，写在外层会让胶囊自己读到的值也变成 none
   （`box-shadow: var(--input-focus-shadow)` 直接失效、聚焦时毫无反馈）。写在字段上
   只掐掉内部 textarea 自己那一圈（EP 的 `.el-textarea__inner:focus`），胶囊仍能读到
   `:root` 基线的柔光环——焦点样式全页仍只有一个来源。 */
.chat-input-field {
  --input-focus-shadow: none;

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

// 停止方块：10px 圆角方块 + currentColor（跟随按钮文字色 --text-inverse，两主题恒为白，
// 落在 --brand-solid 实底 4.92:1，达 WCAG AA 图形 3:1）。不复用图标库的 VideoPause——
// 双竖线是「暂停」语义，方块才是「停止」
.chat-send__stop-glyph {
  width: 10px;
  height: 10px;
  background-color: currentColor;
  border-radius: 2px;
}
</style>
