<script setup lang="ts">
import { ref, watch } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import {
  getManagerEvidence,
  getManagerHoldings,
  getManagerProfile,
  type ManagerEvidenceReuseResult,
  type ManagerHoldingsResult,
  type ManagerProfileResult
} from "@/api/products";
import ManagerEvidenceMatrix from "./mgrSection/ManagerEvidenceMatrix.vue";
import ManagerFundList from "./mgrSection/ManagerFundList.vue";
import ManagerHoldings from "./mgrSection/ManagerHoldings.vue";
import ManagerIdentity from "./mgrSection/ManagerIdentity.vue";
import ManagerRepresentative from "./mgrSection/ManagerRepresentative.vue";
import ManagerScore from "./mgrSection/ManagerScore.vue";

/**
 * 详情页「基金经理」区块（#1970 · 设计 §6 品类矩阵，#1970 扩展改版）。
 *
 * 取数：**两个端点并发**，互不阻塞
 * - `GET /api/products/manager-profile/` —— 经理档案 + 任职基金列表
 * - `GET /api/products/manager-holdings/` —— 代表作前十大重仓
 *
 * 拆成两个端点而不是塞在一起：重仓要按 fund_code 查最新报告期，是独立重查询，
 * 而首屏并非总需要它。分开后档案可以先渲染，重仓慢也不拖累整个区块。
 *
 * 入参是 **mgr_code 而非姓名**：库内实测 119 组重名（最多「吴昊」6 位），
 * 姓名不是唯一键。这里把路由 symbol **原样**发出去，不要在前端猜形态——
 * 自选/搜索里点进来的是 `MGR_<mgr_code>`（#1286 命名空间），而详情页路由的 symbol
 * 还会被 `resolve_product_identity` 大写化；**归一收口在后端**
 * （`services/manager/manager_code.py`），前端若自己剥前缀，就会出现「两个地方各剥一半」。
 *
 * **换算全部交给后端**（#1970 扩展 · `services/manager/tenure_display.py`）：
 * 本组件直接用后端给的 `*_display` 文本，**不做任何÷365 / toFixed 换算**。
 * 后端存的是为计算而存的原值（从业天数 5125、规模 307.94），展示口径收口在
 * 服务层单点——前端再写一次换算正是要消灭的那种重复，口径迟早会漂移。
 *
 * 不展示 12 位哈希（设计 §6）：经理类靠「姓名 + 公司」识别，展示哈希对用户无意义。
 *
 * ## 结构（#980 拆分，2026-12-17 重设计）
 *
 * 主文件只留取数与三态；三块内容各自成件：
 * - `mgrSection/ManagerIdentity.vue` —— 身份行 + 风格标签（上移）+ 指标条 + 问一问他
 * - `mgrSection/ManagerFundList.vue` —— 任职基金列表（ProductDisplay + 跳详情）
 * - `mgrSection/ManagerHoldings.vue` —— 前十大重仓 + 报表口径（风格已上移、不再重复基金名）
 * - `mgrSection/mgrModel.ts` —— 涨跌档位、口径文案、截断判定（纯函数，可单测）
 *
 * 风格标签数据来自 holdings 端点，但展示上移到头部：本文件把 `holdings.style_labels`
 * 透传给 ManagerIdentity。两个端点并发、互不阻塞；holdings 慢到时风格行只是不出现，
 * 不拖累身份条渲染。从业年化 / 分年度业绩等字段当前契约没有，A 阶段不渲染占位数字
 * （B 阶段接 FOF 缓存后补，见方案 §4.2 / §6）。
 */
const props = defineProps<{
  /** 经理编码 mgr_code（12 位哈希），非姓名 */
  mgrCode: string;
}>();

const loading = ref(false);
const profile = ref<ManagerProfileResult | null>(null);
const failed = ref(false);

const holdings = ref<ManagerHoldingsResult | null>(null);
const holdingsFailed = ref(false);
const evidence = ref<ManagerEvidenceReuseResult | null>(null);

async function load() {
  if (!props.mgrCode) return;
  loading.value = true;
  failed.value = false;
  holdingsFailed.value = false;
  // 三个端点并发：档案 / 重仓 / 证据矩阵互不阻塞
  const [profileRes, holdingsRes, evidenceRes] = await Promise.allSettled([
    getManagerProfile({ mgr_code: props.mgrCode }),
    getManagerHoldings({ mgr_code: props.mgrCode }),
    getManagerEvidence(props.mgrCode)
  ]);

  if (profileRes.status === "fulfilled") {
    profile.value = profileRes.value.data;
  } else {
    // 非经理编码 / 未收录 / 网络异常：统一降级为空态，不影响详情页其余区块
    profile.value = null;
    failed.value = true;
  }

  if (holdingsRes.status === "fulfilled") {
    holdings.value = holdingsRes.value.data;
  } else {
    holdings.value = null;
    holdingsFailed.value = true;
  }

  evidence.value =
    evidenceRes.status === "fulfilled" ? evidenceRes.value.data : null;
  loading.value = false;
}

watch(() => props.mgrCode, load, { immediate: true });
</script>

<template>
  <CardBlock class="mgr-section">
    <!-- 卡标题原为「基金经理」——与页头副标（品类）逐字重复（#1734 用户反馈）。
         本卡内容其实是「画像 + 任职基金 + 前十大重仓」，改称「投资档案」。 -->
    <SectionHeader title="投资档案" />

    <p v-if="loading" class="mgr-section__hint">正在读取基金经理资料…</p>

    <p v-else-if="failed || !profile" class="mgr-section__hint">
      暂无可展示的基金经理资料
    </p>

    <template v-else>
      <ManagerIdentity
        :profile="profile"
        :style-labels="holdings?.style_labels ?? []"
      />
      <!-- 经理评分 / 画像（2026-12-22）：独立取数（GET /api/products/manager-score/），
           走用户自己的华泰 / 天天基金通道；未连接降级为连接引导，接口失败整块不渲染，
           不阻塞上方档案与下方任职基金 / 重仓。 -->
      <ManagerScore :mgr-code="props.mgrCode" />
      <ManagerRepresentative :representative="profile.representative ?? null" />
      <ManagerFundList :profile="profile" />
      <ManagerEvidenceMatrix :evidence="evidence" />
      <ManagerHoldings :holdings="holdings" :failed="holdingsFailed" />
    </template>
  </CardBlock>
</template>

<style lang="scss" scoped>
/*
 * 只留「加载 / 空态提示」这一条：其余 .mgr-section__* 都渲染在子组件里，
 * 由各子件 @use "./mgrSection/mgr-base" 承接（一份源，三处生效）。
 * 这里不整体 @use，避免把整份底座再编译一遍。
 */
.mgr-section__hint {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}
</style>
