<!--
  PageHeaderBar · 页面统一页头（组件级设计约束，详见 frontend/design.md）
  props:
    - title: 页面主标题
    - subtitle: 副标题（一句话说明这个页面是做什么的，面向小白用户）
    - updatedAt: 更新时间字符串（如 "2026-08-02 更新"），可选
  slots:
    - subtitle: 富内容副标题（多行结构时用，如眉题 + 副信息 + 元信息）；传了该槽
      即渲染槽内容，否则回退 subtitle prop 文案
    - action: 页头右侧页面级操作区

  ⚠️ 摆放约束：本组件**必须挂在页面的块级根节点下**，不要塞进 `display: flex`
  的定宽容器里。它自带 `margin: 0 auto`，而 flex 子项在交叉轴上有 auto 外边距时
  `align-items: stretch` 会失效 ⇒ 页头收缩成内容宽并被居中，标题与下方内容左边缘
  错开（复盘页实测 381 vs 32，1280 视口）。正确形态见 dividends / TransactionList：
  页头在外、定宽 + 内边距由内容区的 shell 承担，两者同值即左边缘对齐（#1501/#1506）。
-->
<template>
  <header class="page-header">
    <div class="page-header__text">
      <OverflowScrollTitle
        v-if="scrollOnOverflow && !hideTitle"
        :text="title"
        class="page-header__title"
        :class="[titleClass]"
      />
      <h1
        v-else
        class="page-header__title"
        :class="[titleClass, { 'page-header__title--sr-only': hideTitle }]"
      >
        {{ title }}
      </h1>
      <!-- 富内容副标题：用 div 而非 p，槽内可含段落 / 列表等块级结构 -->
      <div
        v-if="$slots.subtitle"
        class="page-header__subtitle"
        :class="subtitleClass"
      >
        <slot name="subtitle" />
      </div>
      <p
        v-else-if="subtitle"
        class="page-header__subtitle"
        :class="subtitleClass"
      >
        {{ subtitle }}
      </p>
    </div>
    <div class="page-header__aside">
      <div v-if="updatedAt" class="page-header__updated">
        <span class="page-header__dot" />
        <span>{{ updatedAt }}</span>
      </div>
      <!-- 页面级操作槽（#1714 UI 复核引入）：页头右侧放「历史 / 新对话」这类页面操作，
           消掉「页头 + 页内第二条工具栏」的双层头部。不传该插槽时 DOM 与既有完全一致。 -->
      <div v-if="$slots.action" class="page-header__action">
        <slot name="action" />
      </div>
    </div>
  </header>
</template>

<script setup lang="ts">
import OverflowScrollTitle from "./OverflowScrollTitle.vue";

withDefaults(
  defineProps<{
    title?: string;
    subtitle?: string;
    updatedAt?: string;
    /**
     * 标题 / 副标题的附加类名。**只用于承接页面已有的 e2e 锚点或测试标识**，
     * 不要拿来改排版——视觉一律由 `.page-header__title` / `__subtitle` 与令牌决定。
     * 这样页面迁入统一页头时不必自建第二个标题层（design.md「一层页头」），
     * 也不必为保留旧锚点而复制组件。
     */
    titleClass?: string;
    subtitleClass?: string;
    /** 标题真实溢出时横向滚动展示（#1968；仅长名称页面按需开启，默认关闭） */
    scrollOnOverflow?: boolean;
    /**
     * 视觉隐藏 H1 但保留其语义（读屏器 / 文档大纲 / SEO）。
     * 用于页面身份已由上方导航 badge 表达、再显示大标题会重复的页面（如探市）。
     * 用 sr-only 而非 v-if：删掉 H1 会让页面失去唯一主标题。
     */
    hideTitle?: boolean;
  }>(),
  {
    title: "",
    subtitle: "",
    updatedAt: "",
    titleClass: "",
    subtitleClass: "",
    scrollOnOverflow: false,
    hideTitle: false
  }
);
</script>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

/* 单一来源：frontend/design.md · 页头规范 */
.page-header {
  display: flex;
  gap: var(--space-compact);
  align-items: flex-start;
  justify-content: space-between;
  max-width: var(--layout-content-width);
  padding: 0 var(--space-standard);
  margin: 0 auto var(--space-section);

  /* 窄屏（< 768px）：文字块与更新时间胶囊改为上下排。
     横排时胶囊固定 181px 宽、文字块只能分到剩余空间（375 视口实测仅 129.8px，
     副标题被迫折 4 行）；改列向后副标题拿满整行宽度，同时保住信息优先级
     标题 > 副标题 > 时间戳，也无需给副标题加截断 / tooltip（那会丢信息）。
     横向内边距同步从 --space-standard(24px) 收到 --space-compact(16px)。

     ⚠️ 本块必须留在**基础声明之后**：@include 编译成 @media，而媒体查询不改变
     特异性——挪到 `display: flex` 等声明之前，下面的 gap / padding 覆盖会被
     基础声明压掉（`stylelint --fix` 曾自动这么挪，见 stylelint.config.js 的
     order/order 注解）。 */
  @include bp.below("md") {
    flex-direction: column;
    gap: var(--space-2);
    align-items: flex-start;
    padding: 0 var(--space-compact);

    /* 窄屏右侧容器（更新时间 + 操作槽）撑满整行并左对齐，与文字块同起点 */
    .page-header__aside {
      align-self: stretch;
      justify-content: flex-start;
    }

    /* 列向下文字块自身撑满整行（align-items:flex-start 会让它退化成 fit-content，
       短副标题的页面就会出现「盒子只有一行字宽」的抖动） */
    .page-header__text {
      align-self: stretch;
    }
  }

  /* 文字块必须显式允许收缩（flex 项默认 min-width:auto，即不低于 min-content）：
     否则标题块的下限 + 右侧 nowrap 的更新时间胶囊会一起撑破容器，
     把副标题挤成 4 行并让文档横向溢出。
     只加 min-width，不改 flex 简写——桌面档文字块维持 fit-content，
     像素与改动前逐字相同。 */
  &__text {
    min-width: 0;
  }

  &__title {
    margin: 0;

    /* D17：页面主标题统一走 --text-display（32px/300 细体），design.md 字阶系统 */
    font-size: var(--text-display);
    font-weight: 300;

    /* 1.3 → 1.35：细体 32px 行距 1.3 时上下几乎贴住，中文标题尤其憋 */
    line-height: 1.35;
    color: var(--text-primary);
    letter-spacing: -0.3px;

    /* 视觉隐藏但保留语义：页面身份已由上方导航 badge 表达时，避免大标题重复。
       标准 sr-only 手法，不占布局空间、读屏器仍可读。 */
    &--sr-only {
      position: absolute;
      width: 1px;
      height: 1px;
      padding: 0;
      margin: -1px;
      overflow: hidden;
      white-space: nowrap;
      border: 0;
      clip-path: inset(50%);
    }
  }

  &__subtitle {
    max-width: 640px;

    /* 6px → 10px：标题与副标题是「主-从」两层，行距只差 6px 时读起来是一个段落 */
    margin: 10px 0 0;
    font-size: var(--text-small);
    line-height: 1.6;
    color: var(--text-secondary);

    /* pretty：避免末行只剩一两个字的孤字（副标题多为一句中文，孤字很难看） */
    text-wrap: pretty;
  }

  &__aside {
    display: flex;
    flex: 0 0 auto;
    flex-wrap: wrap;
    gap: var(--space-compact);
    align-items: center;

    /* 右侧胶囊/按钮按**标题行**居中，而不是贴着容器顶边：
       标题行高 1.35 × 32px ≈ 43px，胶囊只有 26px，`align-items: flex-start`
       会让它浮在标题上沿、与四个字的视觉重心错开一截（页头显乱的直接原因）。 */
    min-height: calc(var(--text-display) * 1.35);
  }

  /* 页面级操作槽（#1714 UI 复核）：右对齐、与更新时间胶囊同一行；窄屏随 aside 换行 */
  &__action {
    display: flex;
    gap: var(--space-2);
    align-items: center;
  }

  &__updated {
    display: inline-flex;
    flex: 0 0 auto;
    gap: 6px;
    align-items: center;
    padding: 4px 10px;
    font-size: var(--text-label);
    color: var(--text-tertiary-ink);
    white-space: nowrap;
    background: var(--bg-soft);
    border: 1px solid var(--border-light);
    border-radius: 999px;
  }

  &__dot {
    width: 6px;
    height: 6px;
    background: var(--color-success);
    border-radius: 50%;
  }
}
</style>
