<!-- frontend/src/views/explore/components/ExploreNationalTeamEtfPanel.vue -->
<!--
  探市「国家队ETF」档（汪汪队宽基ETF份额跟踪，免登录）。
  主源 funddb（韭圈儿每日看板 window.SNAPSHOT）+ 兜底 da.cony.fun（结构化 JSON）。
  详见 utils/nationalTeamSources.ts 的合并规则与 types/nationalTeam.ts 的统一契约。
-->
<script setup lang="ts">
import { onMounted } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import NtSummaryCards from "./nationalTeam/NtSummaryCards.vue";
import NtEtfTable from "./nationalTeam/NtEtfTable.vue";
import NtShareTrend from "./nationalTeam/NtShareTrend.vue";
import { useNationalTeamData } from "./nationalTeam/useNationalTeamData";

defineOptions({ name: "ExploreNationalTeamEtfPanel" });

const { loading, failed, data, load } = useNationalTeamData();

const FOOT_NOTE =
  "口径说明：份额为交易所每日公布的「全市场合计」，不能认作国家队实际持仓；" +
  "净申赎 = 份额变动 × 收盘价，为近似估算；「汇金持仓」为 2025 年报前十名持有人口径" +
  "（信披新规后不再逐名披露，仅作历史锚）；深市份额主源可能滞后一天，已用兜底源补新。" +
  "数据来自 funddb（韭圈儿）与 da.cony.fun 的公开数据，仅供研究参考，不构成投资建议。";

onMounted(load);
</script>

<template>
  <section class="nt-panel">
    <div class="nt-panel__head">
      <h2 class="nt-panel__title">国家队ETF · 汪汪队宽基跟踪</h2>
      <span v-if="data" class="nt-panel__date">
        {{ data.asOf }} 行情 · {{ data.shareDate }} 份额
      </span>
      <button
        type="button"
        class="nt-panel__refresh"
        :disabled="loading"
        @click="load"
      >
        {{ loading ? "读取中…" : "刷新" }}
      </button>
    </div>

    <!-- 主源降级提示：funddb 失败、改用 da.cony.fun -->
    <div v-if="data && data.degraded" class="nt-banner">
      主源（funddb）暂不可用，已降级为 da.cony.fun 兜底：仅
      {{ data.rows.length }} 只，无汇金持仓 / 规模。
    </div>

    <CardBlock v-if="loading && !data" class="nt-panel__state">
      正在读取国家队ETF数据…
    </CardBlock>

    <CardBlock v-else-if="failed && !data" class="nt-panel__state">
      国家队ETF数据暂时取不到（两个数据源均不可用），请稍后重试。
    </CardBlock>

    <template v-else-if="data">
      <NtSummaryCards :rows="data.rows" :signal="data.signal" />

      <CardBlock>
        <NtEtfTable
          :rows="data.rows"
          :windows="data.windows"
          :backtest="data.backtest"
        />
      </CardBlock>

      <NtShareTrend :trend="data.trend" />

      <div class="nt-source">
        <span
          class="nt-src"
          :class="data.sourceStatus.funddb === 'ok' ? 'is-ok' : 'is-fail'"
        >
          主源 funddb：{{
            data.sourceStatus.funddb === "ok" ? "正常" : "不可用"
          }}
        </span>
        <span
          class="nt-src"
          :class="data.sourceStatus.cony === 'ok' ? 'is-ok' : 'is-fail'"
        >
          兜底 da.cony.fun：{{
            data.sourceStatus.cony === "ok" ? "正常" : "不可用"
          }}
        </span>
        <span v-if="data.generatedAt" class="nt-src__time">
          生成于 {{ data.generatedAt }}
        </span>
      </div>

      <p class="nt-panel__note">{{ FOOT_NOTE }}</p>
    </template>
  </section>
</template>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

.nt-panel {
  display: flex;
  flex-direction: column;
  gap: 16px;
  max-width: var(--layout-content-width);
  padding: var(--space-standard) 24px 16px;
  margin: 0 auto;

  @include bp.below("md") {
    padding: 0 16px 12px;
  }
}

.nt-panel__head {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: baseline;
}

.nt-panel__title {
  margin: 0;
  font-size: var(--text-title);
  color: var(--text-primary);
}

.nt-panel__date {
  font-size: var(--text-label);
  color: var(--text-tertiary);
}

.nt-panel__refresh {
  padding: 4px 12px;
  margin-left: auto;
  font-size: var(--text-label);
  color: var(--text-secondary);
  cursor: pointer;
  background: var(--bg-soft);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-pill);

  &:disabled {
    color: var(--text-disabled);
    cursor: not-allowed;
  }
}

.nt-banner {
  padding: 10px 14px;
  font-size: var(--text-small);
  color: var(--color-warning-ink);
  background: var(--bg-soft);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
}

.nt-panel__state {
  color: var(--text-tertiary);
  text-align: center;
}

.nt-source {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  align-items: center;
  font-size: var(--text-label);
  color: var(--text-tertiary);
}

.nt-src.is-ok {
  color: var(--color-success-ink, var(--text-secondary));
}

.nt-src.is-fail {
  color: var(--color-warning-ink, var(--text-tertiary));
}

.nt-src__time {
  margin-left: auto;
}

.nt-panel__note {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.7;
  color: var(--text-tertiary);
}
</style>
