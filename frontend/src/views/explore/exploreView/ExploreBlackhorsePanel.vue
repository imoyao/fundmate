<!-- frontend/src/views/explore/exploreView/ExploreBlackhorsePanel.vue -->
<!--
  探市「黑马候选」档（免登录）。两位经理视角的内容收在一档：
  ① 候选池：只读后端季度预计算缓存，不直连 fundfof；主信号是「任期年化回报」——
     任期累计回报按 365/任职天数折年化后的中位数；页面不自行计算，也不把累计值写成长期年化收益。
  ② 同类百分位：华泰 7 维同类百分位榜（原挂在「优选基金池」档，2026-12-30 按 owner 口径迁回：
     基金的事放基金池，经理的事放黑马候选）。口径统一叫「同类百分位」——上游没有
     0~100 评分字段，percent 是 (1 − rank/peer_count) × 100 的同类排名，不能写成「评分」。
-->
<script setup lang="ts">
import { computed, ref } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import ProductDisplay from "@/components/ProductDisplay/index.vue";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import ExploreManagerScoreBoard from "./ExploreManagerScoreBoard.vue";
import {
  annualizedClass,
  bareFundCode,
  formatAnnualized,
  formatDays,
  formatHealthFlags,
  formatPassedRatio,
  formatScale,
  formatScorePercentile,
  fundRoute,
  managerRoute,
  useBlackhorseCandidates
} from "./useBlackhorseCandidates";

defineOptions({ name: "ExploreBlackhorsePanel" });

const DISCLAIMER =
  "数据来源：fundfof 公开任期回报与健康度事实（第三方未授权源，可能调整）· 仅供自主判断，不构成投资建议";
const { candidates, asOf, stale, loading, failed, emptyMessage, load } =
  useBlackhorseCandidates();

/** 档内两视图：候选池（默认）/ 同类百分位榜。两者独立取数，互不受对方空态影响。 */
const CANDIDATE_VIEW = "candidates";
const SCORE_VIEW = "manager_score";
const viewOptions = [
  { value: CANDIDATE_VIEW, label: "候选池" },
  { value: SCORE_VIEW, label: "同类百分位" }
];
const activeView = ref(CANDIDATE_VIEW);
const showScoreBoard = computed(() => activeView.value === SCORE_VIEW);
</script>

<template>
  <div class="bh-layout">
    <CardBlock class="bh-panel">
      <div v-if="!showScoreBoard" class="bh-panel__head">
        <span v-if="asOf" class="bh-panel__asof" :class="{ 'is-stale': stale }">
          {{ stale ? `数据截至 ${asOf}` : `候选池更新于 ${asOf} · 季度刷新` }}
        </span>
        <span class="bh-panel__note">
          按任期年化回报排序 · 仅展示在管满一年且业绩达标的经理
        </span>
      </div>

      <div class="bh-panel__switch">
        <SegmentedControl
          v-model="activeView"
          :options="viewOptions"
          aria-label="黑马候选内容切换"
        />
      </div>

      <!-- 同类百分位榜：头部 as_of / 口径 / 免责声明由子组件接管，不与候选池口径混排。 -->
      <ExploreManagerScoreBoard v-if="showScoreBoard" />
      <p v-else-if="loading && !candidates.length" class="bh-state">
        正在读取候选池…
      </p>
      <p v-else-if="!candidates.length" class="bh-state">
        {{ failed ? "候选数据暂时取不到，请稍后重试。" : emptyMessage }}
      </p>
      <template v-else>
        <div class="bh-table-wrap">
          <table class="bh-table">
            <thead>
              <tr>
                <th scope="col" class="bh-table__left">基金经理</th>
                <th scope="col">管理规模</th>
                <th scope="col">任期年化回报</th>
                <th scope="col">同类百分位</th>
                <th scope="col" class="bh-table__left">代表性基金</th>
                <th scope="col">代表作任期年化</th>
                <th scope="col">健康度关注</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="(row, index) in candidates"
                :key="`${row.manager_name}-${index}`"
              >
                <td class="bh-table__left">
                  <RouterLink
                    v-if="managerRoute(row.mgr_code)"
                    class="bh-manager bh-link"
                    :to="managerRoute(row.mgr_code)"
                  >
                    {{ row.manager_name || "—" }}
                  </RouterLink>
                  <span v-else class="bh-manager">
                    {{ row.manager_name || "—" }}
                  </span>
                  <span class="bh-company">{{ row.company_name || "—" }}</span>
                </td>
                <td class="bh-num">{{ formatScale(row.sum_scale) }}</td>
                <td
                  class="bh-num"
                  :class="annualizedClass(row.median_annualized_return)"
                >
                  {{ formatAnnualized(row.median_annualized_return) }}
                  <span class="bh-samples">
                    {{ row.tenure_count }} 段任期 ·
                    {{ formatPassedRatio(row.passed_tenure_ratio) }}
                  </span>
                </td>
                <!-- 华泰经理同类百分位（本地持久化快照只读；季度候选池与月度刷新节奏匹配，
                     故接入；基金池 13 榜是日更快照，不接）。无百分位显示「—」。 -->
                <td
                  class="bh-num"
                  :title="
                    row.score?.as_of ? `数据截止 ${row.score.as_of}` : undefined
                  "
                >
                  {{ formatScorePercentile(row.score) }}
                </td>
                <td class="bh-table__left">
                  <RouterLink
                    v-if="fundRoute(row.representative?.fund_code)"
                    class="bh-fund bh-link"
                    :to="fundRoute(row.representative?.fund_code)"
                  >
                    <ProductDisplay
                      :name="row.representative?.fund_name || '—'"
                      :symbol="
                        bareFundCode(row.representative?.fund_code) || ''
                      "
                    />
                  </RouterLink>
                  <span v-else class="bh-muted">—</span>
                </td>
                <td
                  class="bh-num"
                  :class="
                    annualizedClass(row.representative?.annualized_return)
                  "
                >
                  {{ formatAnnualized(row.representative?.annualized_return) }}
                  <span class="bh-samples">{{
                    formatDays(row.representative?.days_in_office)
                  }}</span>
                </td>
                <td class="bh-health">
                  {{ formatHealthFlags(row.representative?.health_flags) }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <button type="button" class="bh-reload" @click="load">重新读取</button>
      </template>

      <p v-if="!showScoreBoard" class="bh-disclaimer">{{ DISCLAIMER }}</p>
    </CardBlock>
  </div>
</template>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

.bh-layout {
  max-width: var(--layout-content-width);
  padding: var(--space-standard) 24px 16px;
  margin: 0 auto;

  @include bp.below("md") {
    padding: 16px 16px 12px;
  }
}

.bh-panel {
  &__head {
    display: flex;
    flex-wrap: wrap;
    gap: 12px;
    align-items: baseline;
  }

  &__asof {
    font-size: var(--text-label);
    color: var(--text-tertiary-ink);

    &.is-stale {
      color: var(--color-warning-ink);
    }
  }

  &__note {
    font-size: var(--text-label);
    color: var(--text-tertiary-ink);
  }

  &__switch {
    margin-top: var(--space-4);
    overflow-x: auto;
  }
}

.bh-table-wrap {
  margin-top: var(--space-4);
  overflow-x: auto;
}

.bh-table {
  width: 100%;
  font-size: var(--text-small);

  th {
    padding: 10px;
    font-size: var(--text-label);
    font-weight: 600;
    color: var(--text-secondary);
    text-align: right;
    white-space: nowrap;
    background: var(--bg-muted);
    border-bottom: 1px solid var(--border-default);
  }

  td {
    padding: 12px 10px;
    text-align: right;
    border-bottom: 1px solid var(--border-light);
  }

  tbody tr:hover {
    background: var(--bg-subtle);
  }

  th.bh-table__left,
  td.bh-table__left {
    min-width: 200px;
    text-align: left;
  }
}

.bh-manager,
.bh-company {
  display: block;
}

.bh-link {
  color: var(--brand-ink);
  text-decoration: none;
  text-underline-offset: 2px;

  &:hover {
    text-decoration: underline;
  }

  &:focus-visible {
    outline: none;
    box-shadow: var(--focus-ring);
  }
}

.bh-company,
.bh-samples,
.bh-muted {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.bh-samples {
  display: block;
}

.bh-health {
  max-width: 180px;
  font-size: var(--text-label);
  color: var(--text-secondary);
  text-align: left;
  white-space: normal;
}

.bh-num {
  font-variant-numeric: tabular-nums;
}

.bh-cell--up {
  color: var(--color-rise-ink);
}

.bh-cell--down {
  color: var(--color-fall-ink);
}

.bh-cell--neutral {
  color: var(--text-primary);
}

.bh-fund {
  display: inline-block;
  padding: 0;
  font: inherit;
  color: inherit;
  text-align: left;
  cursor: pointer;
  background: transparent;
  border: none;

  &.bh-link:hover {
    text-decoration: none;
  }
}

.bh-state {
  padding: 32px 0;
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
  text-align: center;
}

.bh-reload {
  padding: 6px 14px;
  margin-top: var(--space-4);
  font-size: var(--text-label);
  color: var(--text-secondary);
  cursor: pointer;
  background: var(--bg-soft);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-pill);
}

.bh-disclaimer {
  padding-top: var(--space-4);
  margin-top: var(--space-4);
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
  border-top: 1px solid var(--border-light);
}
</style>
