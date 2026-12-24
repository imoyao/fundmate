<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useRouter } from "vue-router";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import {
  getManagerDeepAnalysis,
  getManagerSayDo,
  type ManagerDeepAnalysisResult,
  type ManagerSayDoBlock
} from "@/api/products";
import {
  classifyProPanelFailure,
  isUsageLimitExceeded,
  type ProPanelFailure
} from "../proEntitlement";
import { suggestionText, tierLabel, tierSourceLabel } from "./deepModel";
import DeepConclusion from "./deep/DeepConclusion.vue";
import DeepGatePreview from "./deep/DeepGatePreview.vue";
import DeepCorrelation from "./deep/DeepCorrelation.vue";
import DeepDrawdown from "./deep/DeepDrawdown.vue";
import DeepFactor from "./deep/DeepFactor.vue";
import DeepHoldings from "./deep/DeepHoldings.vue";
import DeepQuadrant from "./deep/DeepQuadrant.vue";
import DeepReviewConditions from "./deep/DeepReviewConditions.vue";
import DeepSayDo from "./deep/DeepSayDo.vue";
import DeepScale from "./deep/DeepScale.vue";
import DeepScaleTrend from "./deep/DeepScaleTrend.vue";

/**
 * 经理「深度分析」区块（2026-12-23 S4）。
 *
 * ## 与「投资档案」的分工
 *
 * 档案回答「他是谁、管过什么」（静态画像，全员可见）；本区块回答「这笔超额靠什么赚的、
 * 他什么时候会失灵」（判断层，付费）。**独立成卡**而不是塞进档案：混在一起会让付费墙
 * 把整张档案也一起挡掉。
 *
 * ## 三态分开，不是一 个 failed 布尔
 *
 * 后端未开通回 `403 + error_code=1007`（`PRO_NOT_ENTITLED`），与超时 / 5xx 必须显示
 * 不同文案——对着权益边界说「稍后再来」，等于让用户无限期等一个不会自己变好的状态。
 * 归类复用 `classifyProPanelFailure`（与三个 Pro 区块同一份判据）。
 *
 * ## 四张图只用后端已给的数
 *
 * 每个子组件独立降级（`available=false` 时显示 `reason` 而不是整块消失）：
 * 隐藏会让用户以为这个功能没有这一项。全部数值后端已算好，**前端不做任何换算**。
 */
const props = defineProps<{ mgrCode: string }>();
const router = useRouter();

/**
 * 跳报告页（#4056）。用 `router.push({ name })` 而不是拼路径：路由改名时这里不用跟着改，
 * 且 `name` 与页面 `defineOptions.name` 一致，keep-alive 能命中。
 */
function openReport() {
  if (!props.mgrCode) return;
  void router.push({
    name: "ManagerReport",
    params: { mgrCode: props.mgrCode }
  });
}

const loading = ref(false);
const failure = ref<ProPanelFailure>("none");
/** 本月「N 个经理/月」配额已用完（429 + 3004，#4038），与「未开通」分别渲染 */
const quotaExceeded = ref(false);
const data = ref<ManagerDeepAnalysisResult | null>(null);

/**
 * P2「说与做」是**独立端点、独立三态**：它会触达上游季报对账，慢或失败都不该拖住
 * 其余八块，也不该让整张卡变成「取不到」。故不复用上面的 `data` / `failure`。
 */
const sayDo = ref<ManagerSayDoBlock | null>(null);

/**
 * 因子腿口径（#4042）：切换即重算（不同 legs 走不同指纹，缓存互不干扰）。
 * 选项来自后端 `legs_options`（注册表的唯一来源），前端不硬编码任何指数代码。
 */
const legsKey = ref("default");

const legsOptions = computed(() => data.value?.legs_options ?? []);

function onLegsChange() {
  void load();
}
const sayDoLoading = ref(false);
const sayDoFailure = ref<ProPanelFailure>("none");

async function loadSayDo() {
  sayDo.value = null;
  sayDoFailure.value = "none";
  if (!props.mgrCode) return;
  sayDoLoading.value = true;
  try {
    const res = await getManagerSayDo({ mgr_code: props.mgrCode });
    sayDo.value = res.data;
  } catch (e) {
    sayDo.value = null;
    sayDoFailure.value = classifyProPanelFailure(e);
  } finally {
    sayDoLoading.value = false;
  }
}

async function load() {
  if (!props.mgrCode) return;
  // 并发发起：P2 的上游请求不应排在本地计算后面，也不影响本地计算的完成时机
  void loadSayDo();
  loading.value = true;
  failure.value = "none";
  quotaExceeded.value = false;
  try {
    const res = await getManagerDeepAnalysis({
      mgr_code: props.mgrCode,
      legs: legsKey.value
    });
    data.value = res.data;
  } catch (e) {
    data.value = null;
    quotaExceeded.value = isUsageLimitExceeded(e);
    failure.value = classifyProPanelFailure(e);
  } finally {
    loading.value = false;
  }
}

watch(() => props.mgrCode, load, { immediate: true });

const capTier = computed(() => data.value?.cap_tier ?? null);

const subjectText = computed(() => {
  const s = data.value?.subject;
  if (!s?.fund_code) return "无可分析的在管基金";
  const name = s.fund_name || s.fund_code;
  // 代表作取不到时会退化成「净值点数最多的基金」，界面必须如实说
  return s.is_representative ? name : `${name}（净值最全，非代表作）`;
});

const windowText = computed(() => {
  const w = data.value?.window;
  return w ? `${w.start} ~ ${w.end}（${w.years} 年窗口）` : "";
});
</script>

<template>
  <CardBlock class="mda">
    <SectionHeader
      title="深度分析"
      info="超额来源、风格适应性与回撤特征的可验证拆解。数值口径由后端统一计算，本页不做换算；每块独立降级，缺数据的块会说明原因。"
    >
      <!-- 详情页是索引、报告页是叙事（#4056）：同一份数据两种容器，入口放在这里 -->
      <template #action>
        <button
          v-if="data"
          type="button"
          class="mda__report"
          @click="openReport"
        >
          完整报告 →
        </button>
      </template>
    </SectionHeader>

    <p v-if="loading" class="mda__hint">正在计算深度分析…</p>

    <DeepGatePreview v-else-if="failure === 'entitlement'" />

    <div v-else-if="quotaExceeded" class="mda__gate">
      <p class="mda__gate-title">本月经理深度分析额度已用完</p>
      <p class="mda__gate-body">
        已开通家庭每月可首次分析 N
        个经理；同一经理重复查看不扣额。额度下月自动恢复。
      </p>
    </div>

    <p v-else-if="failure === 'error'" class="mda__hint">
      深度分析暂时取不到，稍后再试。
    </p>

    <p v-else-if="!data" class="mda__hint">暂无可展示的深度分析</p>

    <template v-else>
      <!-- 标的一行：所有图都以它为对象，不写清就成了「某只基金」的黑箱 -->
      <div class="mda__subject">
        <span class="mda__subject-name">{{ subjectText }}</span>
        <span class="mda__subject-meta">{{ windowText }}</span>
        <span v-if="data.as_of" class="mda__subject-meta">
          数据截至 {{ data.as_of }}
        </span>
        <!-- 口径可切换（#4042）：换腿即换一套回归口径，说明文字跟着变 -->
        <label v-if="legsOptions.length > 1" class="mda__legs">
          <span class="mda__subject-meta">因子腿</span>
          <select
            v-model="legsKey"
            class="mda__legs-select"
            :disabled="loading"
            @change="onLegsChange"
          >
            <option v-for="opt in legsOptions" :key="opt.key" :value="opt.key">
              {{ opt.label }}
            </option>
          </select>
        </label>
      </div>
      <p v-if="data.legs?.note" class="mda__legs-note">
        {{ data.legs.note }}（α 与象限都按这套口径计算）
      </p>

      <!-- 结论带放最上面：四张图没有收敛点，用户读完不知道自己该干什么；
           但每句话都必须能回溯到下面的判据，不是凭感觉的评价 -->
      <DeepConclusion :block="data.conclusion" />
      <DeepReviewConditions :block="data.review_conditions" />

      <section class="mda__tier-block">
        <h4 class="mda__title">市值档</h4>
        <div v-if="capTier?.available" class="mda__tier">
          <span class="mda__tier-value">{{
            tierLabel(capTier.effective)
          }}</span>
          <span class="mda__chip">{{ tierSourceLabel(capTier.source) }}</span>
          <span class="mda__tier-note">
            建议 {{ tierLabel(capTier.inferred) }} ·
            {{ suggestionText(capTier.confidence, capTier.threshold_met) }}
          </span>
        </div>
        <p v-else class="mda__hint">
          {{ capTier?.reason || "暂无持仓披露，无法判定市值档" }}
        </p>
        <p v-if="capTier?.conflict" class="mda__warn">
          {{ capTier.conflict_note }}
        </p>
        <p v-else-if="capTier?.user_note" class="mda__hint">
          你的依据：{{ capTier.user_note }}
        </p>
      </section>

      <DeepQuadrant :block="data.quadrants" />
      <DeepFactor :block="data.attribution" />
      <DeepCorrelation :block="data.correlation" />
      <DeepDrawdown :block="data.drawdown" />
      <DeepScale :block="data.scale" />
      <DeepScaleTrend :block="data.scale_trend" />
      <DeepHoldings :block="data.holdings" />

      <!-- 说与做（P2）：独立端点，独立降级。它拿不到时这里只说这一块取不到 -->
      <DeepSayDo v-if="sayDo" :block="sayDo" />
      <p v-else-if="sayDoLoading" class="mda__hint">正在核对季报原文…</p>
      <p v-else-if="sayDoFailure === 'error'" class="mda__hint">
        说与做对照暂时取不到，稍后再试。
      </p>

      <p class="mda__foot">
        口径：市场腿为偏股混合型基金指数、小盘腿为万得微盘股、成长价值腿为大盘成长减大盘价值
        （已做股息漂移校正）；算法版本 {{ data.algo_version
        }}{{ data.cached ? " · 命中缓存" : "" }}。
      </p>
      <!-- 强制出处标注：说与做一节的原文与对账明细来自该源，不得省略或改写 -->
      <p v-if="sayDo?.source_note" class="mda__foot">{{ sayDo.source_note }}</p>
    </template>
  </CardBlock>
</template>

<style lang="scss" scoped>
@use "./mgr-base";

.mda__report {
  padding: 0 var(--space-3);
  font-size: var(--text-small);
  line-height: 26px;
  color: var(--brand-700);
  cursor: pointer;
  background: var(--brand-100);
  border: 0;
  border-radius: var(--radius-pill);
}

.mda__report:hover {
  background: var(--brand-200, var(--brand-100));
}

.mda__report:focus-visible {
  outline: 2px solid var(--brand-700);
  outline-offset: 2px;
}

.mda__hint,
.mda__foot {
  margin: 0;
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.mda__foot {
  margin-top: var(--space-4);
  color: var(--text-tertiary-ink);
}

.mda__gate {
  padding: var(--space-4);
  background: var(--brand-100);
  border-radius: var(--radius-md);
}

.mda__gate-title {
  margin: 0 0 var(--space-1);
  font-size: var(--text-label);
  color: var(--text-primary);
}

.mda__gate-body {
  margin: 0;
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.mda__subject {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-3);
  align-items: baseline;
  margin-top: var(--space-3);
}

.mda__subject-name {
  font-size: var(--text-label);
  color: var(--text-primary);
}

.mda__subject-meta {
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}

.mda__legs {
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
}

.mda__legs-select {
  padding: 0 var(--space-1);
  font-size: var(--text-small);
  color: var(--text-secondary);
  background: var(--bg-subtle, var(--bg-card));
  border: 1px solid var(--border-light);
  border-radius: var(--radius-sm, 4px);
}

.mda__legs-note {
  margin: var(--space-1) 0 0;
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}

.mda__tier-block {
  margin-top: var(--space-5);
}

.mda__title {
  margin: 0 0 var(--space-2);
  font-size: var(--text-label);
  color: var(--text-primary);
}

.mda__tier {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-3);
  align-items: baseline;
}

.mda__tier-value {
  font-size: var(--text-hero);
  color: var(--text-primary);
}

.mda__tier-note {
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}

.mda__chip {
  padding: 0 var(--space-2);
  font-size: var(--text-small);
  line-height: 20px;
  color: var(--brand-ink);
  background: var(--brand-100);
  border-radius: var(--radius-pill);
}

.mda__warn {
  margin: var(--space-2) 0 0;
  font-size: var(--text-small);
  color: var(--color-fall-ink);
}
</style>
