<!--
  组合持有成本与风险（#1941 原卡顺序）：加权年化费率 + 组合级风险三件套。

  数据全部来自后端 `portfolio-cost` / `portfolio-risk`（口径在
  `services/portfolio/portfolio_cost.py` 与 `services/analytics/portfolio_risk.py`）：
  - 持有成本：Σ 权重 × (管理费+托管费+销售服务费)，分母固定为全部基金持仓市值、
    **不归一化**；缺费率的基金进 missing 并拉低覆盖率；
  - 组合风险：年化波动率 / 夏普 / VaR 95% / 最大回撤，样本不足 60 个日收益时四项为
    null 并显示后端 reason——缺数一律「—」，不补 0。

  口径说明与 caveats 收进 SectionHeader 的问号（design.md：口径不铺正文）。
-->
<template>
  <div class="cost-risk-panel">
    <SectionHeader
      title="持有成本与风险"
      :info="headerInfo"
      info-label="组合持有成本与风险口径说明"
    />

    <CardBlock>
      <p v-if="loading" class="cost-risk-panel__hint" role="status">
        组合成本与风险计算中…
      </p>

      <div v-else-if="error" class="cost-risk-panel__error" role="alert">
        <span>组合成本与风险数据加载失败</span>
        <el-button text size="small" @click="load">重试</el-button>
      </div>

      <p v-else-if="degraded" class="cost-risk-panel__hint">
        组合成本与风险暂时取不到，稍后重试
      </p>

      <template v-else>
        <section class="cost-risk-panel__group">
          <h3 class="cost-risk-panel__title">持有成本</h3>
          <p v-if="!cost?.available" class="cost-risk-panel__hint">
            {{ cost?.reason ?? "暂无持有成本数据" }}
          </p>
          <template v-else>
            <dl class="cost-risk-panel__stats">
              <div class="cost-risk-panel__stat">
                <dt class="cost-risk-panel__stat-label">加权年化费率</dt>
                <dd class="cost-risk-panel__stat-value">
                  {{ fmtPct(cost.weighted_annual_rate_pct, 2) }}
                </dd>
              </div>
              <div class="cost-risk-panel__stat">
                <dt class="cost-risk-panel__stat-label">一年费用约</dt>
                <dd class="cost-risk-panel__stat-value">
                  {{ fmtCents(cost.annual_cost_cents) }}
                </dd>
              </div>
              <div class="cost-risk-panel__stat">
                <dt class="cost-risk-panel__stat-label">费率覆盖</dt>
                <dd class="cost-risk-panel__stat-value">
                  {{ fmtPct(cost.coverage_pct, 2) }}
                </dd>
              </div>
            </dl>
            <p v-if="cost.missing_count" class="cost-risk-panel__meta">
              {{ cost.missing_count }}
              只基金运作费率未入库（分母不归一化，覆盖率照实）
            </p>
            <ul v-if="cost.top_funds?.length" class="cost-risk-panel__list">
              <li
                v-for="item in cost.top_funds"
                :key="item.fund_code"
                class="cost-risk-panel__row"
              >
                <span class="cost-risk-panel__name">{{
                  item.fund_name ?? item.fund_code
                }}</span>
                <span class="cost-risk-panel__value">
                  {{ fmtPct(item.annual_rate_pct, 4) }} ·
                  {{ fmtCents(item.annual_cost_cents) }}
                </span>
              </li>
            </ul>
          </template>
        </section>

        <section class="cost-risk-panel__group">
          <h3 class="cost-risk-panel__title">组合风险（近 1 年）</h3>
          <p v-if="!risk?.available" class="cost-risk-panel__hint">
            {{ risk?.reason ?? "暂无组合风险数据" }}
          </p>
          <template v-else>
            <dl class="cost-risk-panel__stats">
              <div class="cost-risk-panel__stat">
                <dt class="cost-risk-panel__stat-label">年化波动率</dt>
                <dd class="cost-risk-panel__stat-value">
                  {{ fmtPct(risk.annual_volatility, 2) }}
                </dd>
              </div>
              <div class="cost-risk-panel__stat">
                <dt class="cost-risk-panel__stat-label">夏普</dt>
                <dd class="cost-risk-panel__stat-value">
                  {{ fmtNum(risk.sharpe, 2) }}
                </dd>
              </div>
              <div class="cost-risk-panel__stat">
                <dt class="cost-risk-panel__stat-label">VaR 95%（单日）</dt>
                <dd class="cost-risk-panel__stat-value">
                  {{ fmtPct(risk.var_95, 2) }}
                </dd>
              </div>
              <div class="cost-risk-panel__stat">
                <dt class="cost-risk-panel__stat-label">按市值约亏</dt>
                <dd class="cost-risk-panel__stat-value">
                  {{ fmtYuan(risk.var_95_yuan) }}
                </dd>
              </div>
              <div class="cost-risk-panel__stat">
                <dt class="cost-risk-panel__stat-label">最大回撤</dt>
                <dd class="cost-risk-panel__stat-value">
                  {{ fmtPct(risk.max_drawdown_pct, 2) }}
                </dd>
              </div>
              <div class="cost-risk-panel__stat">
                <dt class="cost-risk-panel__stat-label">年化收益</dt>
                <dd class="cost-risk-panel__stat-value">
                  {{ fmtPct(risk.annual_return, 2) }}
                </dd>
              </div>
            </dl>
            <p class="cost-risk-panel__meta">{{ riskSampleText }}</p>
          </template>
        </section>

        <p class="cost-risk-panel__disclaimer">客观参考，非投资建议</p>
      </template>
    </CardBlock>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import {
  getPortfolioCost,
  getPortfolioRisk,
  type PortfolioCostData,
  type PortfolioRiskData
} from "@/api/portfolioChecks";
import { centsToYuan, formatAmount } from "@/utils/currency";
import {
  describeMissingFees,
  describeRiskSample,
  fmtNum,
  fmtPct
} from "./portfolioCostRiskModel";

defineOptions({ name: "PortfolioCostRiskPanel" });

const props = defineProps<{
  ledgerId?: number;
  portfolioId?: number;
}>();

const cost = ref<PortfolioCostData | null>(null);
const risk = ref<PortfolioRiskData | null>(null);
const loading = ref(false);
const error = ref(false);

const degraded = computed(
  () => cost.value?.degraded === true || risk.value?.degraded === true
);
const missingText = computed(() => describeMissingFees(cost.value));
const riskSampleText = computed(() => describeRiskSample(risk.value));

const headerInfo = computed(() => {
  const parts = [
    "加权年化费率 = Σ 持仓权重 × 该基金（管理费 + 托管费 + 销售服务费），分母为全部基金持仓市值、缺口不归一化；组合风险由收益日历逐日盈亏与净资产派生。"
  ];
  for (const caveat of cost.value?.caveats ?? []) parts.push(caveat);
  for (const caveat of risk.value?.caveats ?? []) parts.push(caveat);
  return parts.join(" ");
});

/** 元 → 金额文案；缺数「—」 */
const fmtYuan = (yuan: number | null | undefined): string =>
  yuan == null ? "—" : `¥${formatAmount(yuan)}`;

/** 分 → 金额文案；缺数「—」（`centsToYuan` 是分转元的唯一入口，不散写 /100） */
const fmtCents = (cents: number | null | undefined): string =>
  cents == null ? "—" : fmtYuan(centsToYuan(cents));

async function load() {
  loading.value = true;
  error.value = false;
  try {
    const params = {
      ledger_id: props.ledgerId,
      portfolio_id: props.portfolioId
    };
    const [costRes, riskRes] = await Promise.all([
      getPortfolioCost(params),
      getPortfolioRisk(params)
    ]);
    cost.value = costRes.data;
    risk.value = riskRes.data;
  } catch {
    cost.value = null;
    risk.value = null;
    error.value = true;
  } finally {
    loading.value = false;
  }
}

onMounted(load);
watch(() => [props.ledgerId, props.portfolioId], load);
</script>

<style scoped lang="scss">
@use "@/style/breakpoints" as bp;

.cost-risk-panel {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  font-size: var(--text-label);
}

.cost-risk-panel__group {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: var(--space-2) 0;
  border-top: 1px solid var(--border-default);
}

.cost-risk-panel__title {
  margin: 0;
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--text-secondary);
}

.cost-risk-panel__hint,
.cost-risk-panel__meta,
.cost-risk-panel__disclaimer {
  margin: 0;
  color: var(--text-tertiary-ink);
}

.cost-risk-panel__stats {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-3) var(--space-compact);
  margin: 0;
}

.cost-risk-panel__stat {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.cost-risk-panel__stat-label {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.cost-risk-panel__stat-value {
  margin: 0;
  font-size: var(--text-num-strong);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.cost-risk-panel__list {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: 0;
  margin: 0;
  list-style: none;
}

.cost-risk-panel__row {
  display: flex;
  gap: var(--space-2);
  align-items: baseline;
  justify-content: space-between;
}

.cost-risk-panel__name {
  font-weight: 600;
  color: var(--text-primary);
}

.cost-risk-panel__value {
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
}

.cost-risk-panel__error {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  color: var(--color-danger-ink);
}

.cost-risk-panel__disclaimer {
  font-weight: 600;
  color: var(--text-secondary);
}

@include bp.above("md") {
  .cost-risk-panel__stats {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}
</style>
