<script setup lang="ts">
import { computed } from "vue";
import { useRouter } from "vue-router";
import MetricCard from "@/components/MetricCard/index.vue";
import ManagerAnnualChart from "./ManagerAnnualChart.vue";
import MetricGrid from "@/components/MetricGrid/index.vue";
import type { ManagerProfileResult, StyleLabel } from "@/api/products";
import { agentAskQuery } from "@/utils/agentAsk";
import {
  bestReturnValueColor,
  hasTenureData,
  ratePercentText,
  styleIsKey,
  styleTierClass,
  tenureCaption
} from "./mgrModel";

/**
 * 经理画像头部（#980 拆分，2026-12-17 重设计）。
 *
 * 数值直接用后端换算结果，**不在前端做二次换算**：后端存的是为计算而存的原值
 * （从业天数 5125、规模 307.94），展示口径收口在服务层单点（`tenure_display.py`），
 * 前端再写一次 ÷365 就是要消灭的那种重复，口径迟早漂移。
 *
 * 重设计要点（方案 v5 §5）：
 * - **去重**：姓名由 PageHeaderBar 页头承担（#2107：卡内再排一次即纯重复），
 *   本卡只留公司消歧 + 问这个；删掉旧版「{{name}} 的现任基金最佳回报 …」整行；
 *   「最佳回报」数值只在指标条出现一次。
 * - **风格标签上移**：风格胶囊紧跟身份行，不再压在重仓区底部（style_labels 来自
 *   holdings 端点，由父组件透传；缺席即不渲染整行，不留空壳）。
 * - **问一问他**：头部行内操作，from=manager 预填经理语义问题（#1764 扩展）。
 * - **不造假年化**：从业年化 / 分年度业绩字段当前契约没有，A 阶段不渲染占位数字；
 *   B 阶段接入 FOF 缓存后再补（方案 §4.2 / §6）。
 * - **口径解释不铺在页面上**（owner 2026-12-21）：原来每张卡底下的「现任基金中最高 /
 *   分年度收益派生 · 窗口见下 / 现任基金合计 · 见基行事」这类解释性副文案已移进
 *   `MetricCard` 的 `tip`——标题旁一枚问号，悬停才给。**页面正文不再解释数字怎么来的**，
 *   只在真的需要（如口径会让人误解）时留一句简短提示。
 */
const props = defineProps<{
  profile: ManagerProfileResult;
  /** 风格标签（来自 holdings 端点，上移到头部展示） */
  styleLabels?: StyleLabel[];
}>();

const router = useRouter();
const DASH = "—";

const bestColor = computed(() =>
  bestReturnValueColor(props.profile.best_return)
);
/** 两个容易被混成一个数的口径：写进 tip，不铺在页面上 */
const TENURE_ANNUALIZED_TIP =
  "由分年度收益几何平均得出（∏(1+年收益)^(1/年数)−1），窗口见下方柱图";
const BEST_RETURN_TIP = "现任基金里任职回报最高的那只（累计值，与年化不可比）";
const caption = computed(() => tenureCaption(props.profile.tenure_display));
const missingTenure = computed(() => !hasTenureData(props.profile));

// ── 见基行事 FOF 画像（B 阶段，字段缺失时回落本地值，A 阶段行为不变）──
/** 从业年限：FOF experience_time 优先（更权威），回落本地首次任职日推算 */
const experienceYears = computed(() => {
  const fof = props.profile.fof_experience_years;
  if (fof != null && Number.isFinite(fof)) return `${fof.toFixed(2)} 年`;
  return props.profile.tenure_display?.text ?? DASH;
});
/** 从业年限的口径（只在问号悬停出现）：来源不同窗口不同，是「会被误读」的那类 */
const experienceTip = computed(() => {
  const local = caption.value;
  return props.profile.fof_experience_years != null
    ? `见基行事口径：从业年限取上游 experience_time（${local ?? "本地自首次任职起算"}）`
    : local;
});
/** 管理规模：FOF net_value(亿) 优先，回落本地 sum_scale 展示档 */
const scaleValue = computed(() => {
  const fof = props.profile.fof_scale_yi;
  if (fof != null && Number.isFinite(fof)) return fof;
  return props.profile.scale_display?.value ?? DASH;
});
const scaleTip = computed(() =>
  props.profile.fof_scale_yi != null
    ? "现任基金合计（见基行事口径）"
    : "现任基金合计，不含已卸任基金"
);
/** 任职基金数：FOF fund_num_actual 优先（实际在管），回落本地已列数 */
const fundCount = computed(() => {
  const fof = props.profile.fof_fund_count;
  return fof != null && Number.isFinite(fof) ? fof : props.profile.fund_count;
});
/** 主数字与说明必须同口径：主数字用了 FOF 实际在管数时，副文案不能再拿本地
 *  「在任」数（两路来源不同会互相打脸）——改成只留事实，来源进 tip。 */
const fundCountCaption = computed(() => {
  const fof = props.profile.fof_fund_count;
  if (fof != null && Number.isFinite(fof)) return undefined;
  return props.profile.active_fund_count
    ? `在任 ${props.profile.active_fund_count} 只`
    : undefined;
});
const fundCountTip = computed(() =>
  props.profile.fof_fund_count != null
    ? "实际在管基金数（见基行事口径）"
    : "任职基金总数；副文案是已列出条目中的在任数"
);
/** 任职以来年化（FOF 分年度派生；与「最佳回报」口径不同，独立成格） */
const tenureAnnualized = computed(() =>
  ratePercentText(props.profile.fof_tenure_annualized)
);
const tenureAnnualizedColor = computed(() => {
  const v = props.profile.fof_tenure_annualized;
  return v == null
    ? undefined
    : v >= 0
      ? "var(--color-rise-ink)"
      : "var(--color-fall-ink)";
});
/**
 * 代表作（#1864）：口径全在后端 `services/manager/representative_fund.py`
 * （只取权益类 / 在任满 1 年 / 任期区间净值年化 / 年化差 ≤3pp 独管优先），
 * 这里只排版，不排序不换算。`fund_code` 为 null ⇒ 整格不渲染。
 */
const representative = computed(() => props.profile.representative ?? null);
/** 副标只放类型与共管标记（人话短标签）；口径解释走 `BasisTip` 悬停，不写进页面。 */
const representativeCaption = computed(() => {
  const rep = representative.value;
  if (!rep) return undefined;
  // 字段名是 `fund_type`（后端 `manager_representative.build_manager_representative`
  // 出参 / `ManagerRepresentative` 类型同一处；这里曾写成 `fund_variety`，
  // 那个键在这份出参上不存在 ⇒ `vue-tsc` 报 TS2339（合并 #1868 时带入）。
  const parts = [rep.fund_type].filter(Boolean) as string[];
  if (rep.is_co_managed) parts.push("共管");
  return parts.length ? parts.join(" · ") : undefined;
});

/** 履历原文（FOF back_ground），替换设计稿自拟定性判断 */
const bio = computed(() => props.profile.fof_bio?.trim() || null);
const annualRows = computed(() => props.profile.fof_annual ?? []);

const styleBadges = computed(() =>
  (props.styleLabels ?? []).map(lb => ({
    ...lb,
    tierClass: styleTierClass(lb.key),
    isKey: styleIsKey(lb.key)
  }))
);

/** 问一问他：经理名进上下文，MGR_ 编码仅作符号标识（后端归一用），不进预填句 */
function askAboutManager() {
  router.push({
    name: "AgentChat",
    query: agentAskQuery({
      symbol: props.profile.mgr_code,
      name: props.profile.name || "该基金经理",
      from: "manager"
    })
  });
}
</script>

<template>
  <!-- 身份行：公司（重名消歧）+ 行内「问这个」操作。姓名不在这里重复：
       #2107 已定「页头给出名称与品类，卡内再排一次是纯重复」，
       页头 PageHeaderBar 已经渲染了经理名与「基金经理」副标。 -->
  <div class="mgr-section__identity">
    <span class="mgr-section__company">{{ profile.company || DASH }}</span>
    <button
      type="button"
      class="mgr-section__ask"
      aria-label="问这个：基金经理"
      @click="askAboutManager"
    >
      问这个
    </button>
  </div>

  <!-- 风格标签上移：紧跟身份行，独立成块；维度缺席即整块不渲染，不留空壳。
       视觉对齐 HTML 原型的 s-style：标题 + 来源副标 + 主（key 品牌色）/次（灰底）两档。
       标签来自本地持仓判据（basis 可追溯），来源如实标注，不冒充 FOF 定性标签。 -->
  <section v-if="styleBadges.length" class="mgr-section__styles">
    <h3 class="mgr-section__styles-title">
      风格标签
      <span class="mgr-section__styles-src">本地持仓归纳 · 季度更新</span>
    </h3>
    <ul class="mgr-section__styles-list" aria-label="风格标签">
      <li
        v-for="lb in styleBadges"
        :key="lb.key"
        class="mgr-section__style-item"
      >
        <el-tooltip
          :content="lb.basis"
          placement="top"
          :trigger="['hover', 'focus']"
        >
          <span
            class="mgr-section__style-badge"
            :class="[lb.tierClass, { 'is-key': lb.isKey }]"
            tabindex="0"
          >
            {{ lb.label }}
          </span>
        </el-tooltip>
      </li>
    </ul>
  </section>

  <!-- 指标卡：FOF 值优先（更权威），缺失回落本地换算档；前端不做二次换算 -->
  <MetricGrid class="mgr-section__metrics">
    <MetricCard
      title="从业年限"
      :value="experienceYears"
      :tip="experienceTip"
    />
    <MetricCard
      title="管理规模"
      :value="scaleValue"
      :unit="
        profile.fof_scale_yi != null ? '亿元' : profile.scale_display?.unit
      "
      :tip="scaleTip"
    />
    <MetricCard
      v-if="tenureAnnualized"
      title="任职以来年化"
      :value="tenureAnnualized"
      :value-color="tenureAnnualizedColor"
      :tip="TENURE_ANNUALIZED_TIP"
    />
    <MetricCard
      v-if="representative?.fund_code"
      title="代表作"
      :value="representative.fund_name ?? DASH"
      :caption="representativeCaption"
    />
    <MetricCard
      title="最佳回报"
      :value="profile.best_return_display?.text ?? DASH"
      :value-color="bestColor"
      :tip="BEST_RETURN_TIP"
    />
    <MetricCard
      title="任职基金"
      :value="fundCount"
      :unit="fundCount ? '只' : undefined"
      :caption="fundCountCaption"
      :tip="fundCountTip"
    />
  </MetricGrid>

  <!-- 履历原文（FOF back_ground）：替换设计稿自拟定性判断，可追溯非编造 -->
  <p v-if="bio" class="mgr-section__bio">{{ bio }}</p>

  <!-- 分年度年化柱图（红涨绿跌，从 0 起；无 FOF 数据整块不渲染） -->
  <ManagerAnnualChart :rows="annualRows" />

  <!-- 任期类字段整片为空时给出定调说明，避免用户以为加载失败 -->
  <p v-if="missingTenure" class="mgr-section__note">
    从业年限与任期起止尚未同步，当前仅展示任职基金名单。
  </p>

  <!-- FOF 来源出处行（工具契约 display_required：品牌名原样保留，不可改写） -->
  <p v-if="profile.fof_source" class="mgr-section__source">
    数据来源：见基行事MCP（fundfof.com）。数据 T+1
    更新，仅供参考，不构成投资建议。
  </p>
</template>

<style lang="scss" scoped>
@use "./mgr-base";
</style>
