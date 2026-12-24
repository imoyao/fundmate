<script setup lang="ts">
import { computed } from "vue";
import type { TtfundPayload, TtfundRiskCell } from "@/api/products";
import { percentText, rankText, signedPercentText } from "./mgrModel";

/**
 * 天天基金经理画像右栏：业绩概览 + 近 1/3/5 年风险指标（2026-12-22）。
 *
 * 用户走查反馈：档案第一行（从业年限 / 在管规模 / 在管基金数 / 学历）与首屏
 * 「投资档案」重复、且代表基金与基金页代表作重复，均已删除；本组件只保留
 * 首屏没有的业绩概览与风险指标，避免信息冗余。
 *
 * 后端已把单位归一成百分数（-27.1 = -27.10%），前端只做文本化；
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
    <div class="mgr-score-tt__grid">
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
          <table class="detail-table mgr-score-tt__risk">
            <thead>
              <tr>
                <th scope="col">指标</th>
                <th
                  v-for="w in RISK_WINDOWS"
                  :key="w.key"
                  scope="col"
                  class="detail-table__num"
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
                  class="detail-table__num"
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
    </div>

    <p class="mgr-score-tt__foot">
      <template v-if="payload.as_of">数据截止 {{ payload.as_of }} · </template
      >来源：天天基金。{{ payload.risk_disclaimer || "" }}
    </p>
  </div>
</template>

<style lang="scss" scoped>
.mgr-score-tt {
  /* 窄容器：业绩概览在上、风险表在下（原两栏布局里的上下顺序）。 */
  &__grid {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-4) var(--space-6);
  }

  &__perf {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
    gap: var(--space-2) var(--space-4);
    padding: 0;
    margin: 0;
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

  /* 块间距由 __grid 的 gap 统一给（两栏 / 一栏都靠它），故不再写
     `&__block + &__block { margin-top }`——那样两栏时右侧标题会被顶下 16px，
     与左侧标题错位。 */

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
    tbody th {
      font-weight: 500;
      color: var(--text-secondary);
      white-space: nowrap;
    }
  }

  &__risk-value {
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

/* 宽容器：业绩概览与风险表左右并排 —— 概览是 6 个短数字，风险表要横向空间
   （每格「数值 + 名次」两行、共 4 列），故给表更大的轨道。
   同 ManagerScoreRadar：本块必须写在基础规则之后，容器查询不改变特异性。 */
@container mgr-score (min-width: 720px) {
  .mgr-score-tt__grid {
    grid-template-columns: minmax(0, 2fr) minmax(0, 3fr);
    align-items: start;
  }
}
</style>
