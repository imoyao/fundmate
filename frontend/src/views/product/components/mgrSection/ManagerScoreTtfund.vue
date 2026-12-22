<script setup lang="ts">
import { computed } from "vue";
import type { TtfundPayload, TtfundRiskCell } from "@/api/products";
import { percentText, rankText, signedPercentText } from "./mgrModel";

/**
 * 天天基金经理画像：档案 + 业绩概览 + 近 1/3/5 年风险指标（2026-12-22）。
 *
 * 后端已把单位归一成百分数（-27.1 = -27.10%）、规模换算成亿元，前端只做文本化；
 * 缺失字段一律显示「—」，不编造。
 *
 * ⚠️ 排名（rank / rank_total）原样展示，不推断「越高越好」的方向：上游只给序号。
 */
const props = defineProps<{ payload: TtfundPayload }>();

const RISK_WINDOWS = [
  { key: "year_1", label: "近1年" },
  { key: "year_3", label: "近3年" },
  { key: "year_5", label: "近5年" }
] as const;

const RISK_ROWS = [
  { key: "max_drawdown", label: "最大回撤", suffix: "%" },
  { key: "sharpe", label: "夏普比率", suffix: "" },
  { key: "volatility", label: "波动率", suffix: "%" }
] as const;

function riskCell(metric: string, win: string): TtfundRiskCell | null {
  return props.payload.risk_metrics?.[metric]?.[win] ?? null;
}

function riskValueText(metric: string, cell: TtfundRiskCell | null): string {
  if (!cell || !Number.isFinite(cell.value)) return "—";
  const suffix = RISK_ROWS.find(r => r.key === metric)?.suffix ?? "";
  return `${cell.value.toFixed(2)}${suffix}`;
}

const profileFacts = computed(() => {
  const p = props.payload.profile;
  return [
    {
      label: "从业年限",
      value: p.experience_years != null ? `${p.experience_years} 年` : "—"
    },
    {
      label: "在管规模",
      value: p.total_aum_yi != null ? `${p.total_aum_yi} 亿元` : "—"
    },
    {
      label: "在管基金",
      value: p.current_fund_count != null ? `${p.current_fund_count} 只` : "—"
    },
    { label: "学历", value: p.education || "—" }
  ];
});

const perfItems = computed(() => {
  const p = props.payload.performance;
  return [
    { label: "年化回报", value: signedPercentText(p.annualized_return) },
    { label: "今年以来", value: signedPercentText(p.ytd_return) },
    { label: "近3年", value: signedPercentText(p.return_3y) },
    { label: "近5年", value: signedPercentText(p.return_5y) },
    { label: "跑赢基准胜率", value: percentText(p.win_rate_vs_benchmark) },
    {
      label: "成立以来最佳回报",
      value: signedPercentText(p.best_return_since_inception)
    }
  ];
});
</script>

<template>
  <div class="mgr-score-tt">
    <dl class="mgr-score-tt__facts">
      <div
        v-for="item in profileFacts"
        :key="item.label"
        class="mgr-score-tt__fact"
      >
        <dt class="mgr-score-tt__label">{{ item.label }}</dt>
        <dd class="mgr-score-tt__value">{{ item.value }}</dd>
      </div>
    </dl>

    <p
      v-if="payload.profile.representative_fund_name"
      class="mgr-score-tt__rep"
    >
      代表基金：{{ payload.profile.representative_fund_name }}
      <template
        v-if="payload.profile.representative_fund_manage_return != null"
      >
        · 任期回报
        {{
          signedPercentText(payload.profile.representative_fund_manage_return)
        }}
      </template>
    </p>

    <div class="mgr-score-tt__block">
      <h4 class="mgr-score-tt__subtitle">业绩概览</h4>
      <dl class="mgr-score-tt__perf">
        <div
          v-for="item in perfItems"
          :key="item.label"
          class="mgr-score-tt__perf-item"
        >
          <dt class="mgr-score-tt__label">{{ item.label }}</dt>
          <dd class="mgr-score-tt__value">{{ item.value }}</dd>
        </div>
      </dl>
    </div>

    <div class="mgr-score-tt__block">
      <h4 class="mgr-score-tt__subtitle">风险指标（同类排名）</h4>
      <div class="mgr-score-tt__table-wrap">
        <table class="mgr-score-tt__risk">
          <thead>
            <tr>
              <th scope="col">指标</th>
              <th
                v-for="w in RISK_WINDOWS"
                :key="w.key"
                scope="col"
                class="mgr-score-tt__risk-col"
              >
                {{ w.label }}
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in RISK_ROWS" :key="row.key">
              <th scope="row">{{ row.label }}</th>
              <td
                v-for="w in RISK_WINDOWS"
                :key="w.key"
                class="mgr-score-tt__risk-col"
              >
                <span class="mgr-score-tt__risk-value">{{
                  riskValueText(row.key, riskCell(row.key, w.key))
                }}</span>
                <span
                  v-if="
                    riskCell(row.key, w.key) &&
                    rankText(
                      riskCell(row.key, w.key)?.rank,
                      riskCell(row.key, w.key)?.rank_total
                    )
                  "
                  class="mgr-score-tt__risk-rank"
                >
                  {{
                    rankText(
                      riskCell(row.key, w.key)?.rank,
                      riskCell(row.key, w.key)?.rank_total
                    )
                  }}
                </span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <p class="mgr-score-tt__foot">
      <template v-if="payload.as_of">数据截止 {{ payload.as_of }} · </template
      >来源：天天基金。{{ payload.risk_disclaimer || "" }}
    </p>
  </div>
</template>

<style lang="scss" scoped>
.mgr-score-tt {
  &__facts,
  &__perf {
    display: grid;
    gap: var(--space-2) var(--space-4);
    padding: 0;
    margin: 0;
  }

  &__facts {
    grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
  }

  &__perf {
    grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
  }

  &__label {
    margin: 0;
    font-size: var(--text-label);
    color: var(--text-tertiary-ink);
  }

  &__value {
    margin: 2px 0 0;
    font-size: var(--text-small);
    font-weight: 500;
    font-variant-numeric: tabular-nums;
    color: var(--text-primary);
  }

  &__rep {
    margin: var(--space-3) 0 0;
    font-size: var(--text-label);
    line-height: 1.6;
    color: var(--text-secondary);
  }

  &__block {
    margin-top: var(--space-4);
  }

  &__subtitle {
    margin: 0 0 var(--space-2);
    font-size: var(--text-label);
    font-weight: 600;
    color: var(--text-primary);
  }

  &__table-wrap {
    overflow-x: auto;
  }

  &__risk {
    width: 100%;
    font-size: var(--text-label);
    border-collapse: collapse;

    th,
    td {
      padding: 6px 8px;
      text-align: left;
      border-bottom: 1px solid var(--border-light);
    }

    thead th {
      font-weight: 500;
      color: var(--text-tertiary-ink);
    }

    tbody th {
      font-weight: 500;
      color: var(--text-secondary);
      white-space: nowrap;
    }
  }

  &__risk-col {
    text-align: right !important;
  }

  &__risk-value {
    font-variant-numeric: tabular-nums;
    color: var(--text-primary);
  }

  &__risk-rank {
    display: block;
    font-variant-numeric: tabular-nums;
    color: var(--text-tertiary-ink);
  }

  &__foot {
    margin: var(--space-3) 0 0;
    font-size: var(--text-label);
    line-height: 1.6;
    color: var(--text-tertiary-ink);
  }
}
</style>
