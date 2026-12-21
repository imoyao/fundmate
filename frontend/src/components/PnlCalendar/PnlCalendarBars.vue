<!--
  PnlCalendarBars · 收益日历的「柱状图」视图（#1812，#1925 泛化为三粒度共用）

  从 PnlCalendar 拆出（父组件长期超 `check_vue_size.mjs` 的 400 行软阈值）。
  拆分理由不是「凑行数」：柱状图与日历图是**两种呈现角度**，
  日历回答「哪几天」，柱状回答「区间起伏」，各自的数据整形逻辑也不同。

  #1925 起同一份柱状几何被日 / 月 / 年三粒度复用，只是「一根柱」的含义变了：
    day    一根柱 = 一天（月内逐日）
    month  一根柱 = 一个月（年内逐月）
    year   一根柱 = 一年（窗口内逐年）
  故 props 为归一化输入（`days` 或 `periods`，后端保证二者只有一侧非空），
  柱标签由数据自身推导——**不新建第二个柱状组件**（AGENTS.md 强制复用清单）。

  #1942 修几何（用户原话：「现在的柱状图很怪异，不符合预期」）：
  旧实现用 `margin-top / margin-bottom: 50%` 把零轴居中，而 **CSS 的垂直百分比外边距
  是按包含块的「宽度」解析的**（不是高度）。于是柱子的偏移量随容器宽度变化：
  日视图在宽卡片里每根柱被顶出 20+px、年视图只有 3 根柱时更是被顶出一个屏高，
  整排柱子飞出绘图区——这不是「审美问题」，是几何算错了。
  现在改为**绝对定位 + top/bottom 百分比**（top/bottom 的百分比按高度解析），
  并补一条真实的零轴线；柱宽加 `max-width` 上限，避免「只有 2–3 根柱」时
  被拉成占满全宽的色块（与 `PnlCalendarPeriodGrid` 的格子同一个约束）。
-->

<template>
  <div class="pnl-calendar-bars" role="img" :aria-label="ariaLabel">
    <div class="pnl-calendar-bars__plot">
      <!-- 零轴：没有它，正负柱分居上下两半却看不出「零在哪」 -->
      <span class="pnl-calendar-bars__axis" aria-hidden="true" />
      <div class="pnl-calendar-bars__slots">
        <!-- 悬浮卡片取代浏览器原生 `title`（#1942 ③），内容与日历图共用同一个组件 -->
        <el-tooltip
          v-for="bar in bars"
          :key="bar.key"
          placement="top"
          :show-after="120"
          :hide-after="0"
          popper-class="rich-tip"
          :trigger="['hover', 'focus']"
        >
          <div
            class="pnl-calendar-bars__slot"
            :class="{ 'is-clickable': drillable }"
            :role="drillable ? 'button' : undefined"
            :tabindex="drillable ? 0 : undefined"
            :aria-label="
              drillable ? '下钻查看 ' + bar.label + ' 明细' : undefined
            "
            @click="drillable && emit('select', bar.key)"
            @keydown.enter="drillable && emit('select', bar.key)"
            @keydown.space.prevent="drillable && emit('select', bar.key)"
          >
            <span
              v-if="bar.hasBar"
              class="pnl-calendar-bars__bar"
              :style="bar.style"
            />
          </div>
          <template #content>
            <PnlCalendarUnitTip
              :name="bar.name"
              :state="bar.state"
              :pnl="bar.pnl"
              :rate="bar.rate"
            />
          </template>
        </el-tooltip>
      </div>
    </div>
    <div class="pnl-calendar-bars__labels" aria-hidden="true">
      <span
        v-for="bar in bars"
        :key="bar.key"
        class="pnl-calendar-bars__label"
        >{{ bar.label }}</span
      >
    </div>
    <!-- 下钻发现性：柱状图没有方格图那种「按钮」暗示，加一行小字点明可下钻
         （用户原始反馈「点年选年」找不到入口的直接原因）。仅月 / 年粒度（drillable）。 -->
    <p v-if="drillable" class="pnl-calendar-bars__drill-hint">
      点击柱体可下钻查看更细粒度
    </p>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import type {
  PnlCalendarDay,
  PnlCalendarPeriod,
  PnlCalendarState
} from "@/api/summary";
import PnlCalendarUnitTip from "./PnlCalendarUnitTip.vue";
import {
  isMonthKey,
  maxAbsPnl,
  valueIn,
  type PnlCalendarValueMode
} from "./helpers";

defineOptions({ name: "PnlCalendarBars" });

/** 点击某根柱下钻（仅 `drillable` 时由父组件绑定）：`key` 即期间键
   日粒度 `YYYY-MM-DD` / 月粒度 `YYYY-MM` / 年粒度 `YYYY` */
const emit = defineEmits<{ select: [key: string] }>();

// 四个 prop 都由父组件必传（`days` / `periods` 二选一传空数组），故不给
// withDefaults 默认值——eslint `vue/no-required-prop-with-default` 会把
// 「required + default」判为冗余（CI 用 --max-warnings 0，warning 也算红）。
const props = withDefaults(
  defineProps<{
    /** 日粒度：当月逐日序列（月 / 年粒度下后端回空数组） */
    days?: PnlCalendarDay[];
    /** 月 / 年粒度：期间聚合序列（日粒度下后端回空数组） */
    periods?: PnlCalendarPeriod[];
    /** 展示用区间标签，如 "2026 年 9 月" / "2026 年" / "2024–2026 年" */
    rangeLabel: string;
    /** 区间盈亏合计（元），仅用于 aria 描述 */
    total: number;
    /** 区间收益率（%），仅用于 aria 描述；`null` = 不可算 */
    rangeRate?: number | null;
    /** 数字口径（#1942 ②）：柱高与 aria 都按它取数 */
    mode?: PnlCalendarValueMode;
    /** 是否可点击下钻：仅月 / 年粒度由父组件传入（日粒度是叶子，不传）。
        为 true 时整列（含无柱的空槽）可点，emit `select` 带该期间键 */
    drillable?: boolean;
  }>(),
  { rangeRate: null, mode: "amount", drillable: false }
);

interface Normalized {
  key: string;
  /** 柱下标：日粒度取「几号」，月粒度取「几月」，年粒度取年份 */
  label: string;
  name: string;
  state: PnlCalendarState;
  pnl: number | null;
  rate: number | null;
}

/** 把两种输入整形为同一份柱序列（后端保证 `days` / `periods` 只有一侧非空） */
const items = computed<Normalized[]>(() => {
  if (props.periods?.length) {
    return props.periods.map(p => ({
      key: p.period,
      // 月键 `2026-09` → 9（月），年键 `2026` → 2026（年）；精确匹配，非「长度==7」
      label: isMonthKey(p.period)
        ? String(Number(p.period.slice(5)))
        : p.period,
      name: p.period,
      state: p.state,
      pnl: p.pnl,
      rate: p.rate
    }));
  }
  return (props.days ?? []).map(d => ({
    key: d.date,
    label: String(Number(d.date.slice(8, 10))),
    name: d.date,
    state: d.state,
    pnl: d.daily_pnl,
    rate: d.rate
  }));
});

interface BarItem {
  key: string;
  label: string;
  /** 悬浮卡片要的原始信息（`PnlCalendarUnitTip` 的入参），不再自己拼一行字符串 */
  name: string;
  state: PnlCalendarState;
  pnl: number | null;
  rate: number | null;
  /** 有真实数值才画柱；`null`（未同步 / 休市 / 无持仓 / 收益率不可算）整根不画 */
  hasBar: boolean;
  style: Record<string, string>;
}

const bars = computed<BarItem[]>(() => {
  // 分母按**当前口径**取数：金额与收益率的量纲不同，不能共用一套高度映射
  const denom =
    maxAbsPnl(items.value.map(it => valueIn(props.mode, it.pnl, it.rate))) || 1;

  return items.value.map(it => {
    // 柱高占半区（0~50%），零轴居中：正数向上撑、负数向下撑。
    // `height` / `top` / `bottom` 的百分比都按**绘图区高度**解析，
    // 不会像垂直 margin 那样按宽度算（#1942 的根因）。
    const value = valueIn(props.mode, it.pnl, it.rate);
    const height =
      value == null ? 0 : Math.min(Math.abs(value) / denom, 1) * 50;
    const style: Record<string, string> = {};
    if (value == null) {
      // 无数据：不画。画一根 0 高度的灰线会被读成「幅度极小」，正是「缺数据
      // 不能画成 0」的反面（日历图用空白格表达同一件事）。
      //
      // 收益率口径下还有第二种 `null`：有金额但没有「前一日基准」⇒ 收益率不可算。
      // 同样不画——把不可算画成零轴短横会与「真实为零」混淆。
    } else if (value > 0) {
      style.height = `${height}%`;
      style.bottom = "50%";
      style.backgroundColor = "var(--color-rise)";
    } else if (value < 0) {
      style.height = `${height}%`;
      style.top = "50%";
      style.backgroundColor = "var(--color-fall)";
    } else {
      // 真实为零：在零轴上画一道短横，与「无数据」可辨
      style.height = "2px";
      style.top = "calc(50% - 1px)";
      style.backgroundColor = "var(--border-default)";
    }
    return {
      key: it.key,
      label: it.label,
      name: it.name,
      state: it.state,
      pnl: it.pnl,
      rate: it.rate,
      hasBar: value != null,
      style
    };
  });
});

const ariaLabel = computed(() => {
  const unit = props.periods?.length ? "期间" : "逐日";
  // 合计也随口径说话：切换后读屏拿到的单位必须与屏幕上的数字一致
  const totalText =
    props.mode === "rate"
      ? props.rangeRate == null
        ? "区间收益率不可算"
        : `合计 ${props.rangeRate}%`
      : `合计 ${props.total} 元`;
  return `${props.rangeLabel}${unit}收益柱状图，${totalText}`;
});
</script>

<style lang="scss" scoped>
.pnl-calendar-bars {
  display: flex;

  /* #2033：宿主给了确定高度就填满，没给仍是自然高（另两处宿主逐像素不变）。
     `min-height: 0` 与方格网格外层同理：没有它，flex 项的自动最小尺寸会把
     「绘图区 basis + 标签行 + 下钻提示」的高度顶回来，装不下时溢出卡片而不是压缩绘图区。 */
  flex: 1;
  flex-direction: column;
  gap: 4px;
  min-height: 0;
}

.pnl-calendar-bars__plot {
  position: relative;

  /* flex-basis 沿用原来的 160px，不是新数字：宿主高度不定时绘图区与改动前逐像素
     一致；高度确定时由它吃掉多余空间（basis 160 + grow 1）。柱高用的是
     `top` / `bottom` 的百分比（按高度解析，见文件头），撑高不影响柱的几何。 */
  flex: 1 1 160px;
}

/* 零轴：贯穿整幅绘图区的一条细线（柱子贴着它上下生长） */
.pnl-calendar-bars__axis {
  position: absolute;
  inset-inline: 0;
  top: 50%;
  height: 1px;
  background: var(--border-light);
}

.pnl-calendar-bars__slots {
  position: relative;
  display: flex;
  gap: 2px;
  align-items: stretch;
  height: 100%;
}

.pnl-calendar-bars__slot {
  position: relative;
  flex: 1;
  min-width: 0;
}

/* 可下钻：整列可点（含无柱空槽），hover 给淡信息色背景提示可交互 */
.pnl-calendar-bars__slot.is-clickable {
  cursor: pointer;
}

.pnl-calendar-bars__slot.is-clickable:hover,
.pnl-calendar-bars__slot.is-clickable:focus-visible {
  background: color-mix(in srgb, var(--color-info) 10%, transparent);
  border-radius: 4px;
}

.pnl-calendar-bars__bar {
  position: absolute;
  left: 50%;
  width: 100%;

  /* 上限：只有 2–3 根柱时不被拉成占满全宽的色块（与方格图同一个约束） */
  max-width: 24px;
  min-height: 2px;
  border-radius: 2px;
  transform: translateX(-50%);
  transition: height 0.2s ease;
}

/* 标签行与柱槽同构（同样的 flex 与 gap），故天然对齐 */
.pnl-calendar-bars__labels {
  display: flex;
  gap: 2px;
}

.pnl-calendar-bars__label {
  flex: 1;
  min-width: 0;
  font-size: var(--text-label);
  line-height: 1;
  color: var(--text-tertiary-ink);
  text-align: center;
}

/* 下钻提示：一行小字，不占纵向空间（Voice & Content 规范） */
.pnl-calendar-bars__drill-hint {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.4;
  color: var(--text-tertiary-ink);
  text-align: center;
}
</style>
