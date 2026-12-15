<!-- frontend/src/views/explore/components/nationalTeam/NtEventsAnchors.vue -->
<!--
  第三源 fundfof 高价值设计：
  ① 已验证护盘/减持锚点（A1~B1，点击回放）；
  ② 历史异动事件流（相邻同向归并，按结束日倒序）；
  ③ 方法论与口径（信号算法 / 数据来源 / 合规边界）。
  事件流由 deriveAnomalies 从服务端 z 序列派生，不改统计判据。
-->
<script setup lang="ts">
import { computed, ref } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import { fmtSigned } from "./format";
import { deriveAnomalies } from "@/utils/fundfofSources";
import type { NtFundfofDashboard } from "@/types/nationalTeam";

const props = defineProps<{ dashboard: NtFundfofDashboard }>();
const emit = defineEmits<{ (e: "pick-date", date: string): void }>();

const EVENT_FILTERS = [
  { label: "全部", value: "all" },
  { label: "仅申购", value: "buy" },
  { label: "仅赎回", value: "sell" },
  { label: "仅锚点命中", value: "anchor" }
] as const;
const filter = ref<string>("all");
const expanded = ref(false);

const allEvents = computed(() => deriveAnomalies(props.dashboard, 200));
const events = computed(() => {
  const list = allEvents.value;
  if (filter.value === "buy") return list.filter(e => e.direction === "buy");
  if (filter.value === "sell") return list.filter(e => e.direction === "sell");
  if (filter.value === "anchor") return list.filter(e => !!e.anchor);
  return list;
});
const visibleEvents = computed(() =>
  expanded.value ? events.value : events.value.slice(0, 12)
);

function anchorRange(a: { start: string; end: string }) {
  emit("pick-date", a.end);
}
function pickEvent(date: string) {
  emit("pick-date", date);
}
</script>

<template>
  <div class="nt-events">
    <CardBlock>
      <SectionHeader
        title="已验证护盘 / 减持锚点"
        info="历史公开事件窗口，用来检验信号成色；点击回放至窗口结束日。"
      />
      <div class="nt-anchor-grid">
        <button
          v-for="a in dashboard.anchors"
          :key="a.id"
          type="button"
          class="nt-anchor"
          :class="a.direction === 'buy' ? 'is-buy' : 'is-sell'"
          @click="anchorRange(a)"
        >
          <span class="nt-anchor__head">
            <b>{{ a.id }}</b>
            <span>{{ a.label }}</span>
          </span>
          <span class="nt-anchor__date">{{ a.start }} ~ {{ a.end }}</span>
          <span class="nt-anchor__desc">{{ a.desc }}</span>
        </button>
      </div>
    </CardBlock>

    <CardBlock>
      <SectionHeader title="历史异动事件流">
        <template #action>
          <div class="nt-ev-tabs">
            <button
              v-for="f in EVENT_FILTERS"
              :key="f.value"
              type="button"
              :class="{ 'is-active': filter === f.value }"
              @click="filter = f.value"
            >
              {{ f.label }}
            </button>
          </div>
        </template>
      </SectionHeader>
      <p class="nt-ev-hint">
        事件＝相邻 ≤3 交易日同向合并，按结束日倒序；peak z
        为区间峰值，累计净申购为区间合计。
      </p>
      <div v-if="visibleEvents.length" class="nt-ev-table">
        <div class="nt-ev-row nt-ev-row--head">
          <span>起始</span><span>结束</span><span>类别</span><span>方向</span>
          <span>峰值z</span><span>持续</span><span>累计净申购(亿)</span
          ><span>锚点</span>
        </div>
        <button
          v-for="(e, i) in visibleEvents"
          :key="e.start + e.categoryId + i"
          type="button"
          class="nt-ev-row"
          @click="pickEvent(e.end)"
        >
          <span>{{ e.start }}</span>
          <span>{{ e.end }}</span>
          <span>{{ e.category }}</span>
          <span :class="e.direction === 'buy' ? 'is-buy' : 'is-sell'">
            {{ e.direction === "buy" ? "申购" : "赎回" }}
          </span>
          <span class="num">{{ e.peakZ.toFixed(1) }}</span>
          <span class="num">{{ e.days }}</span>
          <span class="num" :class="e.cumYi >= 0 ? 'is-buy' : 'is-sell'">{{
            fmtSigned(e.cumYi, 1)
          }}</span>
          <span>{{ e.anchor || "—" }}</span>
        </button>
      </div>
      <p v-else class="nt-ev-empty">该筛选下暂无事件。</p>
      <button
        v-if="events.length > 12"
        type="button"
        class="nt-ev-more"
        @click="expanded = !expanded"
      >
        {{ expanded ? "收起" : `展开更多（共 ${events.length} 条）` }}
      </button>
    </CardBlock>

    <CardBlock>
      <SectionHeader title="方法论与口径" />
      <ul class="nt-method">
        <li>
          <b>数据：</b>宽基 ETF 一级市场每日份额变化（2023-01 起，{{
            dashboard.n_days
          }}
          个交易日）；正＝申购、负＝赎回，缺失顺延记 0。
        </li>
        <li>
          <b>类别 z：</b>头部 ETF 份额逐日加总后算 60 交易日滚动 z（A500 用 30
          日）；只用当天及之前数据，无前视偏差。
        </li>
        <li>
          <b>分级：</b>|z|&lt;2 正常、2~3 关注、3~6 异动(3σ)、≥6
          极端(6σ)；申购红、赎回绿。
        </li>
        <li>
          <b>共振：</b>类别内 ≥60% 成分同向且 ≥1 只自身 |z|≥3
          才标记，抑制单只噪音。
        </li>
        <li>
          <b>综合指数：</b>6 个核心类别（不含观察层 A500）按 20 日均成交额加权
          z，clip ±6 后映射 0-100，50 中性。
        </li>
        <li class="nt-method__warn">
          <b>合规边界：</b
          >净额为全市场申赎净额、非特定机构专属；本台只表达异常申赎/托底信号，不断言某主体买入。仅供学习交流，不构成投资建议。
        </li>
      </ul>
      <p class="nt-method__gen">
        生成于 {{ dashboard.generated }} · 数据截至
        {{ dashboard.latest_day }}（T+1）
      </p>
    </CardBlock>
  </div>
</template>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

.nt-events {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.nt-anchor-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  margin-top: 8px;

  @include bp.below("sm") {
    grid-template-columns: 1fr;
  }
}

.nt-anchor {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 10px 12px;
  text-align: left;
  cursor: pointer;
  background: var(--bg-soft);
  border: 1px solid var(--border-light);
  border-left: 3px solid var(--color-rise);
  border-radius: var(--radius-md);

  &.is-sell {
    border-left-color: var(--color-fall);
  }
}

.nt-anchor__head {
  display: flex;
  gap: 8px;
  align-items: baseline;
}

.nt-anchor__head b {
  font-size: var(--text-small);
  color: var(--brand-700, #e34f38);
}

.nt-anchor__head span {
  font-size: var(--text-small);
  color: var(--text-primary);
}

.nt-anchor__date {
  font-family: var(--font-mono);
  font-size: var(--text-label);
  color: var(--text-tertiary);
}

.nt-anchor__desc {
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-secondary);
}

.nt-ev-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.nt-ev-tabs button {
  padding: 3px 10px;
  font-size: var(--text-label);
  color: var(--text-secondary);
  cursor: pointer;
  background: var(--bg-soft);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-pill);

  &.is-active {
    color: var(--brand-700, #e34f38);
    border-color: var(--brand-700, #e34f38);
  }
}

.nt-ev-hint {
  margin: 8px 0;
  font-size: var(--text-label);
  color: var(--text-tertiary);
}

.nt-ev-table {
  font-size: var(--text-small);
}

.nt-ev-row {
  display: grid;
  grid-template-columns: repeat(2, 1fr) 1.1fr 0.7fr 0.6fr 0.5fr 1.1fr 0.6fr;
  gap: 6px;
  align-items: center;
  width: 100%;
  padding: 8px 4px;
  color: var(--text-primary);
  text-align: left;
  background: none;
  border: 0;
  border-bottom: 1px solid var(--border-light);

  @include bp.below("md") {
    grid-template-columns: repeat(4, 1fr);
  }

  &:not(.nt-ev-row--head):hover {
    cursor: pointer;
    background: var(--bg-hover);
  }
}

.nt-ev-row--head {
  font-size: var(--text-label);
  color: var(--text-tertiary);
}

.num {
  font-variant-numeric: tabular-nums;
  text-align: right;
}

.is-buy {
  color: var(--color-rise-ink);
}

.is-sell {
  color: var(--color-fall-ink);
}

.nt-ev-empty {
  padding: 20px;
  font-size: var(--text-small);
  color: var(--text-tertiary);
  text-align: center;
}

.nt-ev-more {
  display: block;
  padding: 6px 14px;
  margin: 12px auto 0;
  font-size: var(--text-label);
  color: var(--text-secondary);
  cursor: pointer;
  background: var(--bg-soft);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-pill);
}

.nt-method {
  padding-left: 18px;
  margin: 8px 0 0;
  font-size: var(--text-small);
  line-height: 1.8;
  color: var(--text-secondary);

  li {
    margin-bottom: 4px;
  }

  b {
    font-weight: 500;
    color: var(--text-primary);
  }
}

.nt-method__warn {
  color: var(--color-warning-ink);
}

.nt-method__gen {
  margin: 12px 0 0;
  font-size: var(--text-label);
  color: var(--text-tertiary);
}
</style>
