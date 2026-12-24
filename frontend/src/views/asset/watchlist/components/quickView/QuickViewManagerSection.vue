<script setup lang="ts">
import { computed } from "vue";
import { Icon as IconifyIconOffline } from "@iconify/vue";
import DrawerSection from "@/components/ProductDrawer/DrawerSection.vue";
import type { ManagerProfileResult } from "@/api/products/manager";
import {
  ratePercentText,
  representativeAnnualizedText
} from "@/views/product/components/mgrSection/mgrModel";

/**
 * 基金经理速览的「代表作 / 年化」（#1864）。
 *
 * 用户反馈：经理抽屉原来只显示公司名，而且头部已经有一次、正文「公司」分区又一次，
 * 重复且没有决策价值。这里改成展示代表作（在管基金）与任职年化，公司名仅在头部保留一次。
 *
 * 数据缺失一律不渲染对应条目（不写「—」占位）；三条全缺时给一句空态，
 * 区块本身常驻（否则抽屉在加载中 / 无数据两种状态下都是一片空白）。
 */
defineOptions({ name: "QuickViewManagerSection" });

const props = defineProps<{
  loading: boolean;
  profile: ManagerProfileResult | null;
}>();

/**
 * 代表作**取后端口径**（#1864）：`manager-profile.representative` 一份，
 * 与经理详情页 / 重仓区同一只——前端不再自己挑（旧实现按 `is_classic` → 在任
 * 列表取前 5 只，和详情页可能给出两只不同的「代表作」）。
 */
const representative = computed(() => props.profile?.representative ?? null);
const repAnnualized = computed(() =>
  representativeAnnualizedText(representative.value?.annualized_return ?? null)
);

const annualized = computed(() => {
  const raw = props.profile?.fof_tenure_annualized;
  return typeof raw === "number" && isFinite(raw) ? raw : null;
});

const tenure = computed(() => props.profile?.tenure_display?.text ?? null);

/**
 * 任职年化是**小数**口径（后端 `geometric_annualized`：0.223547 = 22.35%）。
 * 一律走 `ratePercentText`（×100 + 定精度 + 带符号），不在本组件里手写
 * `toFixed` —— 2026-12-23 实测正是这里少乘 100，业绩 22% 的经理显示成 0.22%，
 * 而经理详情页（ManagerIdentity）同一字段是对的。
 */
const annualizedText = computed(() => ratePercentText(annualized.value));

const hasContent = computed(
  () =>
    representative.value != null ||
    annualized.value != null ||
    tenure.value != null
);
</script>

<template>
  <!--
    区块**常驻**（不再 `v-if="loading || hasContent"`）：自选里的经理行没有别的正文，
    整块消失会让抽屉在「加载中」与「没数据」两种状态下都变成一片空白，
    用户读成「抽屉坏了」（2026-12-23 反馈）。故：加载给骨架、无数据给一句空态。
  -->
  <DrawerSection title="代表作与业绩">
    <!-- 骨架：3 行占位，行高与真实 pd-row 一致，加载完成后不跳版 -->
    <dl v-if="loading" class="pd-list" aria-hidden="true">
      <div v-for="n in 3" :key="n" class="pd-row">
        <dt class="pd-row__label">
          <span class="qvm-skeleton qvm-skeleton--label" />
        </dt>
        <dd class="pd-row__value">
          <span class="qvm-skeleton qvm-skeleton--value" />
        </dd>
      </div>
    </dl>
    <p v-else-if="!hasContent" class="pd-hint">暂无该经理的资料</p>
    <dl v-else class="pd-list">
      <div v-if="tenure" class="pd-row">
        <dt class="pd-row__label">从业年限</dt>
        <dd class="pd-row__value">{{ tenure }}</dd>
      </div>
      <div v-if="annualized != null" class="pd-row">
        <dt class="pd-row__label">任职年化</dt>
        <dd
          class="pd-row__value"
          :class="annualized >= 0 ? 'qvm--rise' : 'qvm--fall'"
        >
          {{ annualizedText }}
        </dd>
      </div>
      <div v-if="representative" class="pd-row">
        <dt class="pd-row__label">
          代表作
          <!-- 口径原文只进悬停：用户明确说过页面上的解释性文字太多（#1864） -->
          <el-tooltip
            :content="representative.basis"
            placement="top"
            :trigger="['hover', 'focus']"
          >
            <span
              class="qvm-tip"
              tabindex="0"
              role="img"
              :aria-label="representative.basis"
            >
              <IconifyIconOffline icon="ep:question-filled" />
            </span>
          </el-tooltip>
        </dt>
        <dd class="pd-row__value">
          <span class="qvm-fund">{{ representative.fund_name }}</span>
          <span v-if="repAnnualized" class="qvm-rep-ann">
            任期年化 {{ repAnnualized }}
          </span>
        </dd>
      </div>
    </dl>
  </DrawerSection>
</template>

<style scoped lang="scss">
@use "@/style/skeleton" as sk;

.qvm--rise {
  color: var(--color-rise-ink);
}

.qvm--fall {
  color: var(--color-fall-ink);
}

/* 加载骨架：灰条流光与表格 / 页面骨架同一来源（@/style/skeleton 的 wave-bar），
   本文件只定尺寸。高度 12px 与 --text-label 一行文字齐平，加载完成后不跳版。 */
.qvm-skeleton {
  display: block;
  height: 12px;

  @include sk.wave-bar;
}

.qvm-skeleton--label {
  width: 56px;
}

.qvm-skeleton--value {
  width: 88px;
}

.qvm-fund {
  display: inline-block;
  margin-right: var(--space-2);
  color: var(--text-secondary);
}

.qvm-rep-ann {
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
}

.qvm-tip {
  display: inline-flex;
  align-items: center;
  margin-left: 4px;
  font-size: var(--text-label);

  /* 同 SectionHeader.__info 的问号基线（--text-tertiary-ink） */
  color: var(--text-tertiary-ink);
  cursor: help;

  &:focus-visible {
    outline: 2px solid var(--brand-700);
    outline-offset: 2px;
    border-radius: 50%;
  }
}

.pd-row {
  flex-wrap: wrap;
}
</style>
