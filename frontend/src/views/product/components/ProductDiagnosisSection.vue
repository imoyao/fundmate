<!--
  基金体检 / 证据卡（#1942 → 2026-12-23 迁入「高级洞察 Pro」付费框，#1944 补情景分布）。

  只呈现事实与口径，不输出评分、买卖指令或方向建议；固定带「客观参考，非投资建议」。
  端点 `/api/products/pro-diagnosis/` 由后端 `@require_pro_feature('pro-diagnosis')` 拦截：
  未开通家庭回 403 + error_code=1007，本块渲染权益未开通态（与故障分开，见 proEntitlement.ts）。

  ## IA（#1941 四段重排，2026-12-23 设计意见）

  「摘要条 + 四段标签条 + 单段证据卡」——一段回答一个问题，四段共用一张证据卡壳，
  默认落在红旗，其余按标签切换（**不**纵向平铺 4 段堆长页，也不折叠）：

  ① 红旗信号 → 有没有需要核查的事实异常
  ② 偏离三层 → 与基准差在哪一层
  ③ 持有成本 → 卖出付多少、每年付多少
  ④ 情景分布 → 历史分布外推的区间和亏损概率

  口径说明（窗口 / 公式 / 为什么两个基准口径）一律进问号（`BasisTip` / `SectionHeader.info`），
  正文只留数字与标签（design.md「口径说明放哪儿」「先删，再重排」）。
-->
<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { fetchProDiagnosis, type FundDiagnosisResult } from "@/api/products";
import SectionHeader from "@/components/SectionHeader/index.vue";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import { useSkeletonThreshold } from "@/composables/useSkeletonThreshold";
import ProductProEntitlementNotice from "./ProductProEntitlementNotice.vue";
import {
  classifyProPanelFailure,
  type ProPanelFailure
} from "./proEntitlement";
import {
  diagnosisSummary,
  diagnosisTabs,
  type DiagnosisTab
} from "./diagnosisModel";
import DiagnosisFlagsPanel from "./diagnosisSection/DiagnosisFlagsPanel.vue";
import DiagnosisDeviationPanel from "./diagnosisSection/DiagnosisDeviationPanel.vue";
import DiagnosisFeePanel from "./diagnosisSection/DiagnosisFeePanel.vue";
import DiagnosisScenarioPanel from "./diagnosisSection/DiagnosisScenarioPanel.vue";

const props = defineProps<{ symbol: string }>();

const loading = ref(false);
/** 失败态三选一（`none` / `entitlement` / `error`），判据见 `proEntitlement.ts` */
const failure = ref<ProPanelFailure>("none");
const data = ref<FundDiagnosisResult | null>(null);

/** 骨架屏 200ms 阈值（design.md：快请求不渲染骨架，避免闪屏） */
const { showSkeleton, startSkeleton, settleSkeleton } = useSkeletonThreshold();

/** 当前段；默认红旗（设计意见：默认落在红旗，其余按标签切换） */
const activeTab = ref<DiagnosisTab>("flags");

const summary = computed(() =>
  data.value ? diagnosisSummary(data.value) : null
);
/** 四段标签条（段是否可用取后端 available，仍可点、卡内显示 reason） */
const tabs = computed(() => diagnosisTabs(data.value));

/** 每段的口径（问号），正文不复述 */
const SEGMENT_INFO: Record<DiagnosisTab, string> = {
  flags:
    "本地可算的事实信号：经理 180 天内变更、规模迷你、成立不足 1 年、高跟踪误差 + 负信息比率、长期跑输基准。只列阈值事实，不评价基金好坏。",
  deviation:
    "三层拆解：股票仓位相对同类中枢、前十大集中度（CR10）相对宽基参考、超额与稳定性（跟踪误差 / 信息比率 / 年化超额）；基准取类别代理基准。",
  fee: "赎回费阶梯按持有期区间（含下界不含上界）展示；年度持有成本 = 管理费 + 托管费 + 销售服务费（年化）。",
  scenario:
    "历史日收益的 20 日块重采样外推（500 条路径、固定种子可复核）。它是历史分布的外推，不是收益预测；分布漂移时失效。"
};

/**
 * 标题问号里的完整口径 = 本段口径 + 后端 caveats。
 *
 * design.md「口径说明放哪儿」：长口径与 caveats 收进问号，**不在正文尾部堆清单**
 * （原来那串 `diagnosis-section__caveats` 已删）。信息一个字没丢，只是换了个载体。
 */
const headerInfo = computed(() => {
  const parts = [SEGMENT_INFO[activeTab.value]];
  const caveats = data.value?.caveats ?? [];
  if (caveats.length) parts.push(...caveats);
  return parts.join(" ");
});

async function load() {
  if (!props.symbol) return;
  loading.value = true;
  startSkeleton();
  failure.value = "none";
  data.value = null;
  try {
    const res = await fetchProDiagnosis(props.symbol);
    data.value = res.data;
  } catch (error) {
    // 权益未开通（403 + error_code=1007）≠ 故障：前者讲边界、后者讲「稍后再试」
    failure.value = classifyProPanelFailure(error);
  } finally {
    settleSkeleton();
    loading.value = false;
  }
}

watch(() => props.symbol, load, { immediate: true });
</script>

<template>
  <section class="diagnosis-section">
    <SectionHeader
      title="基金体检"
      :info="headerInfo"
      info-label="基金体检口径说明"
    >
      <template #badge>
        <span class="diagnosis-section__badge">客观参考</span>
      </template>
    </SectionHeader>

    <p
      v-if="loading && !showSkeleton"
      class="diagnosis-section__state"
      role="status"
    >
      正在读取体检证据卡…
    </p>

    <!-- 骨架屏（200ms 阈值）：形状与最终版式同构（摘要行 + 分段条 + 三行证据），
         换入时不会有高度跳变；快请求全程不渲染，避免「骨架一闪就没」 -->
    <div
      v-if="loading && showSkeleton"
      class="diagnosis-section__skeleton"
      aria-hidden="true"
    >
      <span class="sk-line sk-line--summary" />
      <span class="sk-line sk-line--seg" />
      <span class="sk-line sk-line--row" />
      <span class="sk-line sk-line--row" />
      <span class="sk-line sk-line--row" />
    </div>

    <ProductProEntitlementNotice
      v-else-if="failure === 'entitlement'"
      subject="基金体检"
    />

    <p v-else-if="failure === 'error'" class="diagnosis-section__state">
      体检证据卡暂时取不到，稍后再来看看
    </p>

    <p v-else-if="!data" class="diagnosis-section__state">
      暂无可展示的体检数据
    </p>

    <template v-else>
      <!-- 摘要条：一句话收口「有没有要核查的信号」，与标签条同一行块 -->
      <p v-if="summary" class="diagnosis-section__summary">
        {{ summary.text }}
      </p>

      <!-- 四段标签条：复用全站唯一分段控制器（role=tablist，左右箭头可切） -->
      <div class="diagnosis-section__tabs">
        <SegmentedControl
          v-model="activeTab"
          :options="tabs.map(t => ({ label: t.label, value: t.key }))"
          size="small"
          aria-label="基金体检分项"
        />
      </div>

      <!-- 单段证据卡：四段同壳、不同形 -->
      <div class="diagnosis-section__card">
        <DiagnosisFlagsPanel
          v-if="activeTab === 'flags'"
          :block="data.red_flags"
        />
        <DiagnosisDeviationPanel
          v-else-if="activeTab === 'deviation'"
          :block="data.benchmark_deviation"
          :source="data"
        />
        <DiagnosisFeePanel v-else-if="activeTab === 'fee'" :source="data" />
        <DiagnosisScenarioPanel v-else :source="data" />
      </div>

      <p class="diagnosis-section__disclaimer">{{ data.disclaimer }}</p>
    </template>
  </section>
</template>

<style scoped lang="scss">
@use "@/style/breakpoints" as bp;
@use "@/style/skeleton" as sk;

.diagnosis-section {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: var(--space-3);
  font-size: var(--text-label);
  background: var(--bg-muted);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
}

.diagnosis-section__badge {
  flex-shrink: 0;
  padding: 0 var(--space-2);
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
  background: var(--bg-card);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-pill);
}

.diagnosis-section__state {
  margin: 0;
  color: var(--text-tertiary-ink);
}

/* 骨架屏：形状与最终版式同构（摘要 / 分段条 / 三行证据），换入不跳高 */
.diagnosis-section__skeleton {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.sk-line {
  display: block;
  height: 12px;

  @include sk.wave-bar;
}

.sk-line--summary {
  width: 56%;
}

.sk-line--seg {
  width: 100%;
  height: 34px;
  border-radius: var(--radius-sm);
}

.sk-line--row {
  width: 100%;
  height: 44px;
  margin-top: var(--space-1);
  border-radius: var(--radius-sm);
}

.diagnosis-section__summary {
  margin: 0;
  font-size: var(--text-small);
  font-weight: 600;
  color: var(--text-secondary);
}

/* 标签条：窄屏（320/375）横向滚动、不换行；滚动发生在条内，整页不横滚 */
.diagnosis-section__tabs {
  display: flex;
  max-width: 100%;
  overflow-x: auto;
  scrollbar-width: thin;
}

.diagnosis-section__tabs :deep(.segmented-control) {
  flex: 0 0 auto;
  min-width: max-content;
}

.diagnosis-section__card {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: var(--space-3);
  background: var(--bg-card);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
}

.diagnosis-section__disclaimer {
  margin: 0;
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-secondary);
}

@include bp.above("md") {
  .diagnosis-section__card {
    padding: var(--space-compact);
  }
}
</style>
