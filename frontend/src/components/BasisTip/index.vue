<!--
  BasisTip · 「口径/说明」的统一入口：只给一个问号图标，悬停/聚焦才展开一段话（#1864）。

  为什么要有这个组件（owner 2026-12-21 原话）：
  > 我不喜欢页面那么多解释性文字……比如 A=B+C，这种解释性的文字，我们现在页面上
  > 已经有很多了。……除非是特别重要的一些信息，有一些信息我们首先要自解释，然后
  > 放一个问号图标，说悬停上去之后给用户一个简单的解释就可以了，不要污染我们的页面。

  判据（写成这条纪律，也写成守卫 `scripts/guard_inline_formula_copy.py`）：
  1. **数字先自解释**：标签/单位/图标能说清的，不写句子；
  2. 说不清 → **一枚问号图标 + 悬停**（本组件），不常驻一整段文字；
  3. 公式（`A = B + C`）、机制解释（「可撤销 / 写日志 / 按某口径派生」）**不上页面**，
     放 tooltip 或文档。

  与 `SectionHeader` 的 `info` 并存：那个是「区块标题行」的 ⓘ，本组件给**区块内部**
  的某一行 / 某张卡用（例如表脚、图脚、指标卡下方），二者的气泡载体判据共用
  `utils/tooltipText.ts`（≤48 字深色短语 / >48 字浅色说明卡按句分行），不各写一份。
-->
<template>
  <span class="basis-tip">
    <!-- `:trigger` 显式带 focus：EP 2.14 的 trigger 默认只有 hover，问号虽可
         Tab 到却不弹开口径（#1869 评审 P2 的同一条判据）。口径只靠悬停承载时，
         键盘用户拿不到就等于没有。 -->
    <el-tooltip
      v-if="text"
      :content="rich ? undefined : text"
      placement="top"
      :popper-class="tipClass"
      :trigger="['hover', 'focus']"
    >
      <span
        class="basis-tip__icon"
        tabindex="0"
        role="img"
        :aria-label="ariaLabel || text"
      >
        <IconifyIconOffline icon="ep:question-filled" />
      </span>
      <template v-if="rich" #content>
        <p v-for="(p, i) in paragraphs" :key="i">{{ p }}</p>
      </template>
    </el-tooltip>
    <slot />
  </span>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { Icon as IconifyIconOffline } from "@iconify/vue";
import {
  isRichTipText,
  RICH_TIP_CLASS,
  tipParagraphs,
  tipPopperClass
} from "@/utils/tooltipText";

defineOptions({ name: "BasisTip" });

const props = withDefaults(
  defineProps<{
    /** 口径说明（悬停内容）。空串 = 不渲染问号（调用方应把整块一起去掉） */
    text?: string;
    /** 读屏用名字；默认取 text */
    ariaLabel?: string;
  }>(),
  { text: "", ariaLabel: "" }
);

const rich = computed(() => isRichTipText(props.text));
const paragraphs = computed(() => tipParagraphs(props.text));
/* 插槽路径（多段富内容）与长字符串升格都挂 rich-tip；短句走 EP 默认深色气泡。
   与 SectionHeader 同一份判据——同页两种载体才不会一处卡片一处横条。 */
const tipClass = computed(() =>
  rich.value
    ? `${RICH_TIP_CLASS} rich-tip--paragraphs`
    : tipPopperClass(props.text)
);
</script>

<style scoped lang="scss">
.basis-tip {
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
}

/* 视觉契约与 `SectionHeader` 的 `.section-header__info` / `PnlCalendarCaliberIcon`
   完全一致：同一枚 ep:question-filled、同一份 hover/focus 配色（不给第二套观感）。 */
.basis-tip__icon {
  display: inline-flex;
  flex-shrink: 0;
  align-items: center;
  justify-content: center;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
  cursor: help;
  transition: color 0.15s ease;

  &:hover,
  &:focus-visible {
    color: var(--brand-700);
    outline: none;
  }
}
</style>
