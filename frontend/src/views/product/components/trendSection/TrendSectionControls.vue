<script setup lang="ts">
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import { TREND_VIEW_OPTIONS, type TrendView } from "../trendViewMetrics";
import type { TrendBasis, TrendBasisOption } from "../trendBasisMetrics";
import type { TrendRangeValue } from "../../composables/useProductTrend";

/**
 * 走势卡右上角的**工具栏**（#2171 后续：位置稳定化，从 `ProductTrendSection.vue` 拆出）。
 *
 * ## 判据：位置不许跟着点击跑
 *
 * 用户原话：「点一下这些按钮就动来动去，每一次切换视图之后鼠标都得跟着去追踪。」
 * 要求是「看过之后位置一直不动」。所以本组件的渲染判据**只看这个标的本就该有什么**：
 *
 * | 控件 | 渲染判据（与用户切换态无关） | 不可用时 |
 * |---|---|---|
 * | 区间 / 口径 | 恒定 | — |
 * | 视图（K线 / 折线） | `viewToggleVisible`（有 OHLCV） | 置灰 + 一句原因 |
 * | 买卖点 | `hasDecisionPoints`（有过买卖） | 不置灰：开关本身有效，叠不上时由父级两段说明文字解释 |
 * | 统一大小 / 历轮 | 母能力（有买卖点 / 有历史轮次） | 未勾「买卖点」时置灰 + 一句原因 |
 * | 经理任期 | `hasTenure` | — |
 *
 * ⚠️ **不要把 `v-if` 改回去接用户态**（如 `canToggleView` 含 `basis`、
 * `hasHistoryRounds && showMarkers`）：那正是「按钮乱跑」的成因。若确实要隐藏某个控件，
 * 先问一句「这个标的还有没有这个能力」——按能力隐藏不会随点击变化，按状态隐藏会。
 *
 * ⚠️ 置灰不等于假可操作性（#2453）：置灰项**不可点**且有 tooltip 说明原因；
 * 「可点但无效」才是禁止的形态。原生 disabled 不派发鼠标事件，故 tooltip 的触发层
 * 挂在**外层 `<span>`** 上（`design.md`「置灰语义」同款做法）。
 *
 * 判定口径在 `../trendControlsMetrics.ts`（纯函数 + 单测）；模板层的「恒渲染」没有
 * DOM 断言兜底（本仓无 jsdom），故上表就是 review 时的对照清单。
 */
const props = defineProps<{
  range: TrendRangeValue;
  rangeOptions: readonly { label: string; value: TrendRangeValue }[];
  basis: TrendBasis;
  basisOptions: readonly TrendBasisOption[];
  candleView: TrendView;
  /** 有 OHLCV 能力（`isCandle`）——与「切到哪个口径」无关，保证切换器不消失 */
  viewToggleVisible: boolean;
  /** 视图切换器的置灰原因；空串 = 可用 */
  viewDisabledReason: string;
  showMarkers: boolean;
  /** 统一大小 / 历轮的置灰原因；空串 = 可用 */
  subToggleReason: string;
  unifiedSize: boolean;
  showHistoryRounds: boolean;
  hasHistoryRounds: boolean;
  showTenure: boolean;
  hasTenure: boolean;
  hasDecisionPoints: boolean;
}>();

const emit = defineEmits<{
  (e: "pick-range", value: TrendRangeValue): void;
  (e: "update:basis", value: TrendBasis): void;
  (e: "update:candle-view", value: TrendView): void;
  (e: "update:show-markers", value: boolean): void;
  (e: "update:unified-size", value: boolean): void;
  (e: "update:show-history-rounds", value: boolean): void;
  (e: "update:show-tenure", value: boolean): void;
}>();

/** `el-checkbox` 的 model-value 是 `boolean | string | number`，统一收成布尔 */
const asBool = (v: boolean | string | number) => v === true;
</script>

<template>
  <!-- 必须自己套一层 flex-wrap 容器（#2039）：SectionHeader 的 action 槽会随窄容器收缩，
       但**只有调用方内层是可折行容器时才会折行**——否则多枚控件直接溢出卡片。 -->
  <div class="trend-controls">
    <SegmentedControl
      :model-value="range"
      :options="rangeOptions"
      size="small"
      ariaLabel="切换走势区间"
      @update:model-value="emit('pick-range', $event)"
    />
    <!-- 口径（#2454）：净值/价格 vs 业绩（区间累计收益率）。与视图维度正交。 -->
    <SegmentedControl
      :model-value="basis"
      :options="basisOptions"
      size="small"
      ariaLabel="切换走势口径"
      @update:model-value="emit('update:basis', $event)"
    />
    <!-- 视图（#2171 后续）：场内有 OHLCV 才渲染；「业绩」口径下**置灰而非隐藏**，
         否则它一消失、右侧全部左移（本组件存在的理由）。 -->
    <el-tooltip
      v-if="viewToggleVisible"
      :content="viewDisabledReason"
      :disabled="!viewDisabledReason"
      placement="bottom"
    >
      <span class="trend-controls__gate">
        <SegmentedControl
          :model-value="candleView"
          :options="TREND_VIEW_OPTIONS"
          size="small"
          ariaLabel="切换走势视图"
          :disabled="!!viewDisabledReason"
          @update:model-value="emit('update:candle-view', $event)"
        />
      </span>
    </el-tooltip>
    <!-- 买卖点（#2171）：渲染看「有没有过买卖」，不看当前能不能叠——
         叠不上时父级有「切到折线视图 →」与区间说明，那是解释层，不是装卸判据。 -->
    <el-checkbox
      v-if="hasDecisionPoints"
      :model-value="showMarkers"
      size="small"
      @update:model-value="emit('update:show-markers', asBool($event))"
    >
      买卖点
    </el-checkbox>
    <!-- 统一大小（#2171 §4.2）：母开关没勾时置灰，不消失。 -->
    <el-tooltip
      v-if="hasDecisionPoints"
      :content="subToggleReason"
      :disabled="!subToggleReason"
      placement="bottom"
    >
      <span class="trend-controls__gate">
        <el-checkbox
          :model-value="unifiedSize"
          :disabled="!!subToggleReason"
          size="small"
          @update:model-value="emit('update:unified-size', asBool($event))"
        >
          统一大小
        </el-checkbox>
      </span>
    </el-tooltip>
    <!-- 历轮（#2171 P1）：渲染只看「有没有历史轮次」，不受「买卖点」勾选态影响。 -->
    <el-tooltip
      v-if="hasHistoryRounds"
      :content="subToggleReason"
      :disabled="!subToggleReason"
      placement="bottom"
    >
      <span class="trend-controls__gate">
        <el-checkbox
          :model-value="showHistoryRounds"
          :disabled="!!subToggleReason"
          size="small"
          @update:model-value="
            emit('update:show-history-rounds', asBool($event))
          "
        >
          历轮
        </el-checkbox>
      </span>
    </el-tooltip>
    <!-- 经理任期（#3719）：仅基金有任期数据时渲染（能力判定，稳定）。 -->
    <el-checkbox
      v-if="hasTenure"
      :model-value="showTenure"
      size="small"
      @update:model-value="emit('update:show-tenure', asBool($event))"
    >
      经理任期
    </el-checkbox>
  </div>
</template>

<style scoped>
/* action 槽的内层容器：**必须可折行**（#2039）。SectionHeader 的槽会收缩，但只有在
   调用方内层 `flex-wrap: wrap` 时才折行——否则区间/视图/复选框一排直接溢出卡片。
   `justify-content: flex-end` 让折行后仍贴右对齐。 */
.trend-controls {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2, 8px);
  align-items: center;
  justify-content: flex-end;
}

/* 置灰项的 tooltip 触发层：`display: inline-flex` 让它与原控件等宽，
   包一层不会改变这一排的间距与对齐（否则置灰项会比相邻项多出几像素）。 */
.trend-controls__gate {
  display: inline-flex;
  align-items: center;
}
</style>
