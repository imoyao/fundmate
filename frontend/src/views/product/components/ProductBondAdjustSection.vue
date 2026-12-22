<script setup lang="ts">
import { computed } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import BasisTip from "@/components/BasisTip/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import type { BondAdjustBlock } from "@/api/products";
import {
  ADJUST_EMPTY_TEXT,
  BOND_DASH,
  adjustAfterClass,
  adjustViewState,
  bondPrice
} from "./bondProfileModel";

/**
 * 详情页「下修历史」表（#1875）· 纯展示（props 驱动，无取数）。
 *
 * ## 为什么这块此前做不出来
 *
 * 下修历史在 ``convertible_bond_adjust_logs`` 里，但只有自选列表的三列
 * （次数 / 最近日 / 底价）。一只债可能下修多次（洪涛转债 3 次），每次的
 * 「下修前→后转股价」「下修底价」「生效日」都不同，自选列放不下——只在详情页。
 *
 * ## 三态空态必须分开（D68 的已知限制 → #1875 解开）
 *
 * 明细表里「空集」曾有两种完全不同的含义：**job 没抓过**（未回填）与
 * **抓过确无下修**。此前都显示「—」，读起来把「不知道」说成了「没有」。
 * 现在后端下发 ``adjust.coverage``，本组件按 ``adjustViewState`` 分三态渲染：
 * 「下修明细待补」/「历史无下修记录」/「下修历史暂取不到」——**文案三句不混用**。
 *
 * ## 排序与口径
 *
 * rows 由后端按**股东大会日倒序**返回（前端不重排——后端是唯一排序权威）。
 * 下修后转股价低于下修前时挂 ``is-down``（``--color-fall-ink``，跌色），
 * 语义是「转股价被下调」；缺操作数不着色（不知道就不上色）。
 * 价格一律 ``formatPrice(…, "bond")``（3 位），百分比两位。
 *
 * ## 表格
 *
 * 走共享 ``.detail-table``（#553 / guard_detail_tables）：数字列只加
 * ``detail-table__num``，表头弱色；窄屏只表格内部横滚（外层容器 overflow-x），
 * 首列（股东大会日）sticky 常驻，行不脱钩。下修后列带弱色 ``→`` 前缀作方向提示。
 */
const props = defineProps<{ adjust: BondAdjustBlock }>();

const state = computed(() => adjustViewState(props.adjust));

/** rows 为空时的空态文案（三态三句；rows 非空时不用） */
const emptyText = computed(() => {
  const s = state.value;
  if (s === "rows") return null;
  return ADJUST_EMPTY_TEXT[s];
});

const rows = computed(() => props.adjust.rows ?? []);
</script>

<template>
  <CardBlock class="bond-adjust">
    <SectionHeader
      title="下修历史"
      info="按股东大会日倒序；下修底价随每股净资产逐次变化，逐事件记录"
      info-label="下修历史口径说明"
    />

    <template v-if="state === 'rows'">
      <div class="bond-adjust__table-wrap">
        <table class="detail-table bond-adjust__table">
          <thead>
            <tr>
              <th>股东大会日</th>
              <th class="detail-table__num">下修前转股价</th>
              <th class="detail-table__num">
                下修后转股价
                <BasisTip
                  text="下修后转股价低于下修前，说明转股价被下调；下表以跌色标示。"
                  aria-label="下修后转股价口径说明"
                />
              </th>
              <th class="detail-table__num">
                下修底价
                <BasisTip
                  text="底价随每股净资产逐次变化，不取固定条款值；同一只债每次下修的底价可能不同。"
                  aria-label="下修底价口径说明"
                />
              </th>
              <th>生效日</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="(row, i) in rows"
              :key="`${row.shareholder_meeting_date}-${i}`"
            >
              <td class="bond-adjust__date">
                {{ row.shareholder_meeting_date || BOND_DASH }}
              </td>
              <td class="detail-table__num">
                {{ bondPrice(row.convert_price_before) }}
              </td>
              <td class="detail-table__num">
                <!-- 下修前 → 后：箭头是弱色的方向提示（纯装饰，读屏不念） -->
                <span class="bond-adjust__after">
                  <span
                    v-if="row.convert_price_after != null"
                    class="bond-adjust__arrow"
                    aria-hidden="true"
                    >→</span
                  >
                  <span :class="adjustAfterClass(row)">{{
                    bondPrice(row.convert_price_after)
                  }}</span>
                </span>
              </td>
              <td class="detail-table__num">
                {{ bondPrice(row.adjust_floor_price) }}
              </td>
              <td class="bond-adjust__date">
                {{ row.effective_date || BOND_DASH }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p
        class="bond-adjust__footnote section-footnote section-footnote--spaced"
      >
        共 {{ rows.length }} 次已生效下修 · 按股东大会日倒序
      </p>
    </template>

    <!-- 空态三态分开：未回填 / 确无下修 / 抓取失败（文案互不混用，不留空框） -->
    <div v-else-if="emptyText" class="bond-adjust__empty">
      <p class="bond-adjust__empty-title">{{ emptyText.title }}</p>
      <p class="bond-adjust__empty-hint">{{ emptyText.hint }}</p>
    </div>
  </CardBlock>
</template>

<style scoped>
/* 窄屏只让表格内部横滚（页面级不横滚）：外层容器持有 overflow-x */
.bond-adjust__table-wrap {
  overflow-x: auto;
}

.bond-adjust__table {
  min-width: 560px;
}

.bond-adjust__date {
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

/* 首列常驻（#1875 设计稿「表格内部横滚、首列名称常驻」）：横滚时「股东大会日」不滑走，
   否则行与日期脱钩。背景不透明（--bg-card），免得滚过的数字透在首列下面。 */
.bond-adjust__table th:first-child,
.bond-adjust__table td:first-child {
  /* sticky-table-allow：首列 left:0 横向常驻，非表头 top:0 吸顶——guard_sticky_table 拦的是「thead sticky 被 overflow-x 截断」，与本处无关 */
  position: sticky;
  left: 0;
  z-index: 1;
  background: var(--bg-card);
}

/* 「下修前 → 后」：箭头与数字同一组、不拆行（窄屏下箭头不会单独掉到下一行） */
.bond-adjust__after {
  white-space: nowrap;
}

/* 方向箭头：弱色前缀，数字仍由 is-down 着色（设计稿 .arrow 同款位置） */
.bond-adjust__arrow {
  margin-right: var(--space-1);

  /* 文字级弱色（design.md「凡 color: 用途一律走 -ink」）；设计稿标 --text-tertiary，
     但该令牌白底仅 3.69:1 不达 AA，按规范覆盖 */
  color: var(--text-tertiary-ink);
}

/* 下修后转股价更低：挂「跌」语义色（--color-fall-ink，文字级） */
.is-down {
  font-weight: 600;
  color: var(--color-fall-ink);
}

.bond-adjust__footnote {
  margin-top: var(--space-3);
}

.bond-adjust__empty {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: var(--space-3) var(--space-4);
  background: var(--bg-subtle);
  border-radius: var(--radius-md);
}

.bond-adjust__empty-title {
  margin: 0;
  font-size: var(--text-small);
  font-weight: 600;
  color: var(--text-primary);
}

.bond-adjust__empty-hint {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}
</style>
