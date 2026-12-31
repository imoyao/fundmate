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
import DeepCapTier from "./deep/DeepCapTier.vue";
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
import DeepSubjectBar from "./deep/DeepSubjectBar.vue";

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
 * 对比方案（#4042）：切换即重算（不同方案走不同指纹，缓存互不干扰）。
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
</script>

<template>
  <CardBlock class="mda">
    <SectionHeader
      title="深度分析"
      info="看这位经理的超额靠什么赚、在什么风格环境下顺、什么环境下容易失灵。"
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
        已开通家庭每月可分析的经理个数有限；同一经理再次查看不重复计数，额度下月自动恢复。
      </p>
    </div>

    <p v-else-if="failure === 'error'" class="mda__hint">
      深度分析暂时取不到，稍后再试。
    </p>

    <p v-else-if="!data" class="mda__hint">暂无可展示的深度分析</p>

    <template v-else>
      <!-- 顶部信息栏：分析对象 + 对比基准选择（说明收进问号，不展示内部版本/缓存） -->
      <DeepSubjectBar
        v-model:legs="legsKey"
        :subject="data.subject"
        :window="data.window"
        :as-of="data.as_of"
        :legs-info="data.legs ?? null"
        :legs-options="legsOptions"
        :loading="loading"
        @change="onLegsChange"
      />

      <!-- 结论带放最上面：四张图没有收敛点，用户读完不知道自己该干什么；
           但每句话都必须能回溯到下面的判据，不是凭感觉的评价 -->
      <DeepConclusion :block="data.conclusion" />
      <DeepReviewConditions :block="data.review_conditions" />

      <DeepCapTier :block="capTier" />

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

      <!-- 强制出处标注；合规口径同样收进页脚，不占主卡位 -->
      <p v-if="sayDo?.source_note" class="mda__foot">{{ sayDo.source_note }}</p>
      <p class="mda__foot">档位表示跟踪强度，不是买卖建议。</p>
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
</style>
