<!-- frontend/src/views/explore/components/ExploreNationalTeamEtfPanel.vue -->
<!--
  探市「国家队ETF」档（汪汪队宽基ETF份额跟踪，免登录）。
  主源 funddb（韭圈儿每日看板 window.SNAPSHOT）+ 兜底 da.cony.fun（结构化 JSON）。
  详见 utils/nationalTeamSources.ts 的合并规则与 types/nationalTeam.ts 的统一契约。
-->
<script setup lang="ts">
import { onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import { Icon as IconifyIconOffline } from "@iconify/vue";
import CardBlock from "@/components/CardBlock/index.vue";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import { useAuthState } from "@/composables/useAuthState";
import NtSummaryCards from "./nationalTeam/NtSummaryCards.vue";
import NtEtfTable from "./nationalTeam/NtEtfTable.vue";
import NtShareTrend from "./nationalTeam/NtShareTrend.vue";
import NtSignalMatrix from "./nationalTeam/NtSignalMatrix.vue";
import NtCompositeChart from "./nationalTeam/NtCompositeChart.vue";
import NtAnomalyBoard from "./nationalTeam/NtAnomalyBoard.vue";
import NtEventsAnchors from "./nationalTeam/NtEventsAnchors.vue";
import NtSignalSubscribeDrawer from "./nationalTeam/NtSignalSubscribeDrawer.vue";
import { useNationalTeamData } from "./nationalTeam/useNationalTeamData";

defineOptions({ name: "ExploreNationalTeamEtfPanel" });

const { loading, failed, data, load } = useNationalTeamData();
const { isAuthenticated } = useAuthState();
const router = useRouter();

/** 信号订阅抽屉：仅信号监控档有意义；未登录引导去登录（订阅是家庭级能力）。 */
const subscribeVisible = ref(false);
function openSubscribe() {
  if (!isAuthenticated.value) {
    ElMessage.info("登录后即可订阅国家队信号提醒");
    router.push("/login");
    return;
  }
  subscribeVisible.value = true;
}

/** 第三源视图切换：信号监控（fundfof 增强） / ETF 明细（原有两源） */
const VIEWS = [
  { label: "信号监控", value: "signal" },
  { label: "ETF 明细", value: "detail" }
] as const;
const subView = ref<"signal" | "detail">("signal");

/** 时间机器联动的回放日下标（三个 fundfof 区块共享） */
const dayIdx = ref(0);
watch(
  () => data.value?.fundfof,
  d => {
    if (d?.dates?.length) dayIdx.value = d.dates.length - 1;
  }
);
function pickDay(idx: number) {
  dayIdx.value = idx;
}
function pickDate(date: string) {
  const dates = data.value?.fundfof?.dates;
  if (!dates?.length) return;
  // 锚点结束日可能是非交易日：取 ≤date 的最近交易日
  let i = dates.indexOf(date);
  if (i < 0) {
    i = dates.findIndex(d => d > date);
    i = i < 0 ? dates.length - 1 : i - 1;
  }
  if (i >= 0) dayIdx.value = i;
}

const FOOT_NOTE =
  "口径说明：份额为交易所每日公布的「全市场合计」，不能认作国家队实际持仓；" +
  "净申赎 = 份额变动 × 收盘价，为近似估算；「汇金持仓」为 2025 年报前十名持有人口径" +
  "（信披新规后不再逐名披露，仅作历史锚）；深市份额主源可能滞后一天，已用兜底源补新。" +
  "信号监控来自 fundfof 公开看板（7 类宽基 z-score），另两源为 funddb（韭圈儿）与 da.cony.fun，" +
  "均为公开数据，仅供研究参考，不构成投资建议。";

onMounted(load);
</script>

<template>
  <section class="nt-panel">
    <div class="nt-panel__head">
      <h2 class="nt-panel__title">国家队ETF · 汪汪队宽基跟踪</h2>
      <span v-if="data" class="nt-panel__date">
        {{ data.asOf }} 行情 · {{ data.shareDate }} 份额
      </span>
      <button type="button" class="nt-panel__subscribe" @click="openSubscribe">
        <IconifyIconOffline icon="ep:bell" />
        信号订阅
      </button>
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
      <!-- 子视图切换：信号监控（第三源增强） / ETF 明细（原有两源） -->
      <div class="nt-panel__switch">
        <SegmentedControl
          v-model="subView"
          :options="VIEWS"
          size="small"
          aria-label="国家队视图切换"
        />
      </div>

      <!-- ============ 信号监控：第三源 fundfof 的四个高价值设计 ============ -->
      <template v-if="subView === 'signal' && data.fundfof">
        <NtSignalMatrix
          :dashboard="data.fundfof"
          :active-idx="dayIdx"
          @day-change="pickDay"
        />
        <NtCompositeChart
          :dashboard="data.fundfof"
          :active-idx="dayIdx"
          @pick="pickDay"
        />
        <NtAnomalyBoard
          :dashboard="data.fundfof"
          :day-idx="dayIdx"
          @pick="pickDay"
        />
        <NtEventsAnchors :dashboard="data.fundfof" @pick-date="pickDate" />
        <div class="nt-banner nt-banner--info">
          以下「ETF 明细」来自另两源（funddb /
          da.cony.fun），与本页信号监控口径不同： 前者按单只 ETF
          份额推算，后者按 7 类宽基 z-score 统计，请分别阅读。 切到「ETF
          明细」查看逐只标的。
        </div>
      </template>

      <div v-else-if="subView === 'signal'" class="nt-banner">
        信号监控源（fundfof）暂不可用，可切到「ETF 明细」查看 funddb /
        da.cony.fun 数据。
      </div>

      <!-- ============ ETF 明细：原有两源，视觉零变化 ============ -->
      <template v-else>
        <NtSummaryCards :rows="data.rows" :signal="data.signal" />

        <CardBlock>
          <NtEtfTable
            :rows="data.rows"
            :windows="data.windows"
            :backtest="data.backtest"
          />
        </CardBlock>

        <NtShareTrend :trend="data.trend" />
      </template>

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
        <span
          class="nt-src"
          :class="data.sourceStatus.fundfof === 'ok' ? 'is-ok' : 'is-fail'"
        >
          信号源 fundfof：{{
            data.sourceStatus.fundfof === "ok" ? "正常" : "不可用"
          }}
        </span>
        <span v-if="data.generatedAt" class="nt-src__time">
          生成于 {{ data.generatedAt }}
        </span>
      </div>

      <p class="nt-panel__note">{{ FOOT_NOTE }}</p>
    </template>

    <NtSignalSubscribeDrawer
      v-model="subscribeVisible"
      :categories="data?.fundfof?.categories || []"
    />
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

.nt-panel__subscribe {
  display: inline-flex;
  gap: 5px;
  align-items: center;
  padding: 4px 12px;
  margin-left: auto;
  font-size: var(--text-label);
  color: var(--brand-700, #e34f38);
  cursor: pointer;
  background: var(--bg-soft);
  border: 1px solid var(--brand-700, #e34f38);
  border-radius: var(--radius-pill);
}

.nt-panel__refresh {
  padding: 4px 12px;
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

.nt-banner--info {
  line-height: 1.7;
  color: var(--text-secondary);
}

.nt-panel__switch {
  display: flex;
  justify-content: flex-start;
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
