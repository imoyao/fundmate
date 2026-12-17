<script setup lang="ts">
import { computed } from "vue";
import { useRouter } from "vue-router";
import MetricCard from "@/components/MetricCard/index.vue";
import MetricGrid from "@/components/MetricGrid/index.vue";
import type { ManagerProfileResult, StyleLabel } from "@/api/products";
import { agentAskQuery } from "@/utils/agentAsk";
import {
  bestReturnValueColor,
  hasTenureData,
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
 * - **去重**：姓名只在此出现一次，删掉旧版「{{name}} 的现任基金最佳回报 …」整行；
 *   「最佳回报」数值只在指标条出现一次。
 * - **风格标签上移**：风格胶囊紧跟身份行，不再压在重仓区底部（style_labels 来自
 *   holdings 端点，由父组件透传；缺席即不渲染整行，不留空壳）。
 * - **问一问他**：头部行内操作，from=manager 预填经理语义问题（#1764 扩展）。
 * - **不造假年化**：从业年化 / 分年度业绩字段当前契约没有，A 阶段不渲染占位数字；
 *   B 阶段接入 FOF 缓存后再补（方案 §4.2 / §6）。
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
const caption = computed(() => tenureCaption(props.profile.tenure_display));
const missingTenure = computed(() => !hasTenureData(props.profile));

const styleBadges = computed(() =>
  (props.styleLabels ?? []).map(lb => ({
    ...lb,
    tierClass: styleTierClass(lb.key)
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
  <!-- 身份行：姓名 + 公司（重名靠公司消歧）+ 行内「问这个」操作 -->
  <div class="mgr-section__identity">
    <span class="mgr-section__name">{{ profile.name || DASH }}</span>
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

  <!-- 风格标签上移：紧跟身份行；维度缺席即整行不渲染，不留空壳 -->
  <div v-if="styleBadges.length" class="mgr-section__styles">
    <span class="mgr-section__styles-label">风格</span>
    <ul class="mgr-section__styles-list" aria-label="风格标签">
      <li
        v-for="lb in styleBadges"
        :key="lb.key"
        class="mgr-section__style-item"
      >
        <el-tooltip :content="lb.basis" placement="top">
          <span
            class="mgr-section__style-badge"
            :class="lb.tierClass"
            tabindex="0"
          >
            {{ lb.label }}
          </span>
        </el-tooltip>
      </li>
    </ul>
  </div>

  <!-- 指标卡：数值直接用后端换算结果，不在前端做二次换算 -->
  <MetricGrid class="mgr-section__metrics">
    <MetricCard
      title="从业年限"
      :value="profile.tenure_display?.text ?? DASH"
      :caption="caption"
    />
    <MetricCard
      title="管理规模"
      :value="profile.scale_display?.value ?? DASH"
      :unit="profile.scale_display ? profile.scale_display.unit : undefined"
      caption="现任基金合计"
    />
    <MetricCard
      title="最佳回报"
      :value="profile.best_return_display?.text ?? DASH"
      :value-color="bestColor"
      caption="现任基金中最高"
    />
    <MetricCard
      title="任职基金"
      :value="profile.fund_count"
      :unit="profile.fund_count ? '只' : undefined"
      :caption="
        profile.active_fund_count
          ? `在任 ${profile.active_fund_count} 只`
          : undefined
      "
    />
  </MetricGrid>

  <!-- 任期类字段整片为空时给出定调说明，避免用户以为加载失败 -->
  <p v-if="missingTenure" class="mgr-section__note">
    从业年限与任期起止尚未同步，当前仅展示任职基金名单。
  </p>
</template>

<style lang="scss" scoped>
@use "./mgr-base";
</style>
