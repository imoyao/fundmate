<script setup lang="ts">
import { computed } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import BasisTip from "@/components/BasisTip/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import type { BondProfileResult } from "@/api/products";
import {
  BOND_DASH,
  bondPct,
  bondPrice,
  hasClauseText,
  isRedeemUrgent,
  redeemProgressText
} from "./bondProfileModel";

/**
 * 详情页「条款与强赎」卡（#1875）· 纯展示（props 驱动，无取数）。
 *
 * ## 范围
 *
 * 可转债的决策核心是条款博弈。本卡承载此前**有列没出口**的三块：
 * 强赎状态（含天数进度）/ 强赎触发价与触发比 / **`redeem_clause` 条款原文**。
 * 数据一次来自 `/api/products/bond-profile/`（父容器 `ProductBondSections` 取数）。
 *
 * ## 口径走问号悬停，不铺解释文字（#1864 owner 拍板）
 *
 * 「强赎天数怎么算」「条款原文来自哪」这类说明放 `BasisTip`（悬停 + 键盘聚焦，
 * `:trigger` 显式带 focus，否则 Tab 到也不弹）。页面上不写解释句
 * （`guard_inline_formula_copy` 会拦常驻公式）。
 *
 * ## 门控：无数据整块不渲染
 *
 * 验收口径（#1875）：无数据时**整块不渲染、不留空框**。判据 `hasClauseCard`
 * 在 `bondProfileModel`（含单测）——四类字段全空即整卡不渲染。
 *
 * ## 配色
 *
 * 强赎状态警示色走 `--color-warning-ink`（文字级），底 / 边用
 * `--color-warning-10` / `--color-warning-30`（柔底两档，与设计稿 `.redeem-badge` 一致），
 * **不**用 `--color-warning`（图形级，白底仅 1.68:1，#1545）。「公告不强赎」不上警示色（中性/利好）。
 */
const props = defineProps<{ profile: BondProfileResult }>();

const progress = computed(() =>
  redeemProgressText(props.profile.redeem_count, props.profile.redeem_required)
);

const urgent = computed(() => isRedeemUrgent(props.profile.redeem_status));

/** 强赎状态 + 天数进度合并成一句（缺哪个就少哪个，不拼半句） */
const statusText = computed(() => {
  const p = props.profile;
  const parts = [p.redeem_status || "", progress.value].filter(Boolean);
  return parts.join(" · ");
});

/** 「关键条款」一行：只列有值的项（缺项不出现，**不**给「—」占位） */
const keyFacts = computed(() => {
  const p = props.profile;
  const out: string[] = [];
  if (p.redeem_trigger_ratio != null) {
    out.push(`强赎触发比 ${bondPct(p.redeem_trigger_ratio)}`);
  }
  if (p.redeem_required != null) out.push(`需达标 ${p.redeem_required} 天`);
  if (p.force_redeem_price != null) {
    out.push(`强赎触发价 ${bondPrice(p.force_redeem_price)} 元`);
  }
  return out;
});

/** 触发进度缺一条腿时：只给单边数值，不给「13 / —」这种半残文案 */
const progressOnly = computed(() => {
  const p = props.profile;
  if (progress.value) return "";
  if (p.redeem_count != null) return `已达 ${p.redeem_count} 天`;
  if (p.redeem_required != null) return `需达标 ${p.redeem_required} 天`;
  return "";
});
</script>

<template>
  <CardBlock class="bond-clause">
    <SectionHeader
      title="条款与强赎"
      info="强赎状态与条款原文本地快照，条款原文来自数据源披露文本"
      info-label="条款与强赎口径说明"
    />

    <dl class="bond-clause__facts">
      <div class="bond-clause__row">
        <dt class="bond-clause__k">
          强赎状态
          <BasisTip
            text="强赎天计数按「近 30 个交易日中收盘价达到强赎触发价的天数」累计，口径以公司公告为准。"
            aria-label="强赎状态口径说明"
          />
        </dt>
        <dd class="bond-clause__v">
          <span
            v-if="statusText"
            class="bond-clause__badge"
            :class="{ 'is-urgent': urgent }"
          >
            <span class="bond-clause__dot" />
            {{ statusText }}
          </span>
          <span v-else class="bond-clause__muted">
            {{ progressOnly || BOND_DASH }}
          </span>
        </dd>
      </div>

      <div v-if="hasClauseText(profile)" class="bond-clause__row">
        <dt class="bond-clause__k">
          强赎条款原文
          <BasisTip
            text="条款原文为数据源披露文本，未做逐字校对；触发与赎回口径以公司公告为准。"
            aria-label="强赎条款原文口径说明"
          />
        </dt>
        <dd class="bond-clause__v">
          <p class="bond-clause__clause">{{ profile.redeem_clause }}</p>
        </dd>
      </div>

      <div v-if="keyFacts.length" class="bond-clause__row">
        <dt class="bond-clause__k">关键条款</dt>
        <dd class="bond-clause__v bond-clause__keyfacts">
          {{ keyFacts.join(" · ") }}
        </dd>
      </div>
    </dl>
  </CardBlock>
</template>

<style scoped lang="scss">
@use "@/style/breakpoints" as bp;

.bond-clause__facts {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  margin: 0;
}

.bond-clause__row {
  display: grid;
  grid-template-columns: 112px 1fr;
  gap: var(--space-4);
  align-items: start;
}

.bond-clause__k {
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
  padding-top: 2px;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.bond-clause__v {
  margin: 0;
  font-size: var(--text-small);
  line-height: 1.7;
  color: var(--text-primary);
}

.bond-clause__badge {
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
  padding: 2px var(--space-3);
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-secondary);

  /* 胶囊不折行：375px 下「13 / 15 天」不能被拆出孤字「天」（设计稿 .redeem-badge 同款） */
  white-space: nowrap;
  background: var(--bg-subtle);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-pill);
}

/* 警示态：字 --color-warning-ink（-10 底上 5.15:1，过 AA）；底 / 边取柔底两档 -10 / -30，
   不用 -ink 画 1px 实线边框——那会让徽章过重、抢「现价」第一数字（#1875 设计稿 .redeem-badge） */
.bond-clause__badge.is-urgent {
  color: var(--color-warning-ink);
  background: var(--color-warning-10);
  border-color: var(--color-warning-30);
}

.bond-clause__dot {
  width: 6px;
  height: 6px;
  background: currentColor;
  border-radius: 50%;
}

.bond-clause__clause {
  padding: var(--space-3) var(--space-4);
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.85;
  color: var(--text-secondary);
  overflow-wrap: anywhere;
  background: var(--bg-subtle);
  border-left: 3px solid var(--brand-400);
  border-radius: 0 var(--radius-sm) var(--radius-sm) 0;
}

.bond-clause__keyfacts {
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
}

.bond-clause__muted {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

/* 窄屏单列：断点走单一来源（_breakpoints.scss 的 sm=640px），不写裸媒体查询 */
@include bp.below("sm") {
  .bond-clause__row {
    grid-template-columns: 1fr;
    gap: var(--space-1);
  }
}
</style>
