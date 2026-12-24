<script setup lang="ts">
import { computed, ref, watch } from "vue";
import BasisTip from "@/components/BasisTip/index.vue";
import { fetchIndexSignals, type IndexSignalsResult } from "@/api/products";
import {
  dcaView,
  drawdownView,
  erpView,
  signalsInfo,
  trendPositionView
} from "./indexSignalsModel";

/**
 * 详情页「指数衍生信号」子区块（#1944 第 1、4 项）：ERP 股债性价比 +
 * 估值分位定投回测 + 回撤位置 + 趋势位置（动量 / 均线偏离）。
 *
 * ## 取数与降级
 *
 * `GET /api/products/index-signals/`（#1944 新增）：PE 取乐咕月频基线（与
 * `index-profile` 的 PE 分位同表同窗口）、10Y 国债取日频（TTL 24h）、指数日线
 * 走 `index-returns` 同一条取数链。三块**各自降级**：任一源缺失只让那一块
 * `available=false` + `reason`，不阻塞其余。
 *
 * ## 口径纪律
 *
 * - **只出事实，不出动作**：「该不该加仓 / 该不该止盈」不由代码代答，只给
 *   「ERP 在近 5 年的哪个位置」「分档定投 vs 定额的历史回测」「离近 1 年最高点多远」；
 * - **不算未来**：定投回测的分位只用「当时已公开的 PE 历史」（扩展窗口）；
 * - **缺数一律「—」**，不补 0、不摆空壳；
 * - 口径与 caveats 进问号（`BasisTip`），不铺页面正文。
 *
 * 本组件是 ProductIndexSection 的**子区块**（同卡内渲染，不单独占导航锚点）。
 */
const props = defineProps<{
  /** 指数代码（裸 6 位码或带前缀形态，后端归一） */
  symbol: string;
}>();

const DASH = "—";

const loading = ref(false);
const failed = ref(false);
const data = ref<IndexSignalsResult | null>(null);

const erp = computed(() => (data.value ? erpView(data.value.erp) : null));
const dca = computed(() =>
  data.value ? dcaView(data.value.dca_backtest) : null
);
const drawdown = computed(() =>
  data.value ? drawdownView(data.value.drawdown_position) : null
);
const trend = computed(() =>
  data.value ? trendPositionView(data.value.trend_position) : null
);
const info = computed(() => signalsInfo(data.value));

async function load() {
  if (!props.symbol) return;
  loading.value = true;
  failed.value = false;
  data.value = null;
  try {
    const res = await fetchIndexSignals(props.symbol);
    data.value = res.data;
  } catch {
    // 接口失败：整块降级，不阻塞指数卡内其余内容（详情页各区块独立降级）
    failed.value = true;
  } finally {
    loading.value = false;
  }
}

watch(() => props.symbol, load, { immediate: true });
</script>

<template>
  <section class="idx-signals">
    <header class="idx-signals__head">
      <h3 class="idx-signals__title">衍生信号</h3>
      <BasisTip v-if="info" :text="info" aria-label="衍生信号口径说明" />
    </header>

    <p v-if="loading" class="idx-signals__hint">正在计算衍生信号…</p>

    <p v-else-if="failed || !data" class="idx-signals__hint">
      暂无可展示的衍生信号
    </p>

    <template v-else>
      <dl class="facts-grid">
        <div class="facts-grid__cell">
          <dt class="facts-grid__label">ERP 股债性价比</dt>
          <dd class="facts-grid__value facts-grid__value--strong">
            {{ erp?.valueText ?? DASH }}
            <span v-if="erp?.available && erp.hint" class="idx-signals__sub">
              {{ erp.hint }}
            </span>
          </dd>
        </div>
        <div class="facts-grid__cell">
          <dt class="facts-grid__label">ERP 近 5 年分位</dt>
          <dd class="facts-grid__value">
            {{ erp?.percentileText ?? DASH }}
          </dd>
        </div>
        <div class="facts-grid__cell">
          <dt class="facts-grid__label">距近 1 年高点</dt>
          <dd class="facts-grid__value facts-grid__value--strong">
            {{ drawdown?.valueText ?? DASH }}
          </dd>
        </div>
      </dl>

      <!-- 不可用的块：只给原因，不摆空壳数字 -->
      <p v-if="erp && !erp.available" class="idx-signals__hint">
        ERP：{{ erp.reason }}
      </p>
      <p v-if="drawdown && !drawdown.available" class="idx-signals__hint">
        {{ drawdown.reason }}
      </p>
      <p v-else-if="drawdown?.metaText" class="idx-signals__meta">
        {{ drawdown.metaText }}
      </p>

      <section class="idx-signals__trend">
        <header class="idx-signals__subhead">
          <h4 class="idx-signals__subtitle">趋势位置</h4>
        </header>

        <p v-if="trend && !trend.available" class="idx-signals__hint">
          {{ trend.reason }}
        </p>

        <template v-else-if="trend">
          <dl class="facts-grid">
            <div
              v-for="row in trend.momentumRows"
              :key="row.key"
              class="facts-grid__cell"
            >
              <dt class="facts-grid__label">{{ row.label }}</dt>
              <dd class="facts-grid__value">{{ row.valueText }}</dd>
            </div>
          </dl>

          <table class="detail-table idx-signals__table">
            <thead>
              <tr>
                <th>均线</th>
                <th class="detail-table__num">均线值</th>
                <th class="detail-table__num">偏离</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in trend.maRows" :key="row.window">
                <td class="idx-signals__label">{{ row.label }}</td>
                <td class="detail-table__num">{{ row.maText }}</td>
                <td class="detail-table__num">{{ row.deviationText }}</td>
              </tr>
            </tbody>
          </table>
        </template>
      </section>

      <section class="idx-signals__dca">
        <header class="idx-signals__subhead">
          <h4 class="idx-signals__subtitle">估值分位定投回测</h4>
        </header>

        <p v-if="dca && !dca.available" class="idx-signals__hint">
          {{ dca.reason }}
        </p>

        <template v-else-if="dca">
          <table class="detail-table idx-signals__table">
            <thead>
              <tr>
                <th />
                <th class="detail-table__num">投入</th>
                <th class="detail-table__num">期末</th>
                <th class="detail-table__num">收益</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td class="idx-signals__label">每月定额</td>
                <td class="detail-table__num">{{ dca.flat.investedText }}</td>
                <td class="detail-table__num">{{ dca.flat.finalText }}</td>
                <td class="detail-table__num">{{ dca.flat.returnText }}</td>
              </tr>
              <tr>
                <td class="idx-signals__label">分位分档</td>
                <td class="detail-table__num">{{ dca.tiered.investedText }}</td>
                <td class="detail-table__num">{{ dca.tiered.finalText }}</td>
                <td class="detail-table__num">{{ dca.tiered.returnText }}</td>
              </tr>
            </tbody>
          </table>
          <p v-if="dca.spanText" class="idx-signals__meta">
            {{ dca.spanText }}
          </p>
          <p v-if="dca.multiplierText" class="idx-signals__meta">
            {{ dca.multiplierText }}
          </p>
        </template>
      </section>

      <p class="section-footnote section-footnote--spaced">
        {{ data.disclaimer }}
      </p>
    </template>
  </section>
</template>

<style scoped lang="scss">
@use "@/style/breakpoints" as bp;

.idx-signals {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  margin-top: var(--space-4);
}

.idx-signals__head {
  display: flex;
  gap: var(--space-1);
  align-items: center;
}

.idx-signals__title {
  margin: 0;
  font-size: var(--text-small);
  font-weight: 600;
  color: var(--text-primary);
}

.idx-signals__subtitle {
  margin: 0;
  font-size: var(--text-small);
  font-weight: 600;
  color: var(--text-secondary);
}

.idx-signals__hint,
.idx-signals__meta {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.idx-signals__sub {
  font-size: var(--text-label);
  font-weight: 400;
  color: var(--text-tertiary-ink);
}

.idx-signals__dca,
.idx-signals__trend {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

/* 表格口径统一走 `style/_detail-table.scss`（源 CNB #553）：不在组件里
   再抄一份 width/border-collapse/padding 三件套，数字列右对齐只用 `.detail-table__num`。 */
.idx-signals__label {
  color: var(--text-secondary);
}

@include bp.above("sm") {
  .idx-signals {
    gap: var(--space-compact);
  }
}
</style>
