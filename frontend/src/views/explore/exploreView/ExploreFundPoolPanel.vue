<!-- frontend/src/views/explore/exploreView/ExploreFundPoolPanel.vue -->
<!--
  探市「基金池优选」档（免登录）。只呈现第三方已算好的公开榜单：不自行计算，也不造数。
  榜单 key 与字段口径以 /api/market/fund-pool/ 为准；切榜即切列，不画上游没有的指标。
-->
<script setup lang="ts">
import { computed, ref } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import ProductDisplay from "@/components/ProductDisplay/index.vue";
import ExploreManagerScoreBoard from "./ExploreManagerScoreBoard.vue";
import {
  bareFundCode,
  cellClass,
  cellText,
  medalClass,
  rankText,
  tagList,
  useFundPool
} from "./useFundPool";
import { completenessOf } from "./fundPoolFacts";

defineOptions({ name: "ExploreFundPoolPanel" });

const DISCLAIMER = "数据来源：见基行事公开榜单 · 仅供查看，不构成投资建议";
/** 顶部切换器里的「经理评分」项：不是基金池榜单，单独用 showManagerBoard 记账。 */
const MANAGER_KEY = "manager_score";
const {
  boards,
  asOf,
  stale,
  loading,
  failed,
  activeKey,
  boardOptions,
  activeBoard,
  rows,
  columns,
  openFund
} = useFundPool();

/* 经理评分独立于基金池取数：基金池为空 / 失败 / 还没加载完时，这一项仍要能切到。 */
const panelOptions = computed(() => [
  ...boardOptions.value,
  { value: MANAGER_KEY, label: "经理评分" }
]);
const showManagerBoard = ref(false);
const panelKey = computed({
  get: () => (showManagerBoard.value ? MANAGER_KEY : activeKey.value),
  set: (value: string) => {
    showManagerBoard.value = value === MANAGER_KEY;
    if (!showManagerBoard.value) activeKey.value = value;
  }
});
</script>

<template>
  <div class="fp-layout">
    <CardBlock class="fp-panel">
      <!-- 头部只留数据说明：档位身份由上方 Tab「优选基金池」表达，不再重复大标题。
           榜单口径提示上移到此，与日期同一视线，切榜前后都能看到。 -->
      <div v-if="!showManagerBoard" class="fp-panel__head">
        <span v-if="asOf" class="fp-panel__asof" :class="{ 'is-stale': stale }">
          {{ stale ? `数据截至 ${asOf}` : `榜单净值日期 ${asOf} · 每日更新` }}
        </span>
        <span class="fp-panel__note"
          >综合统计基金出现在各榜单的次数，仅供查看</span
        >
      </div>

      <div class="fp-panel__switch">
        <SegmentedControl
          v-model="panelKey"
          :options="panelOptions"
          aria-label="基金池榜单切换"
        />
      </div>

      <!-- 经理评分榜：头部 as_of / 口径 / 免责声明由子组件接管，不与基金池口径混排。 -->
      <ExploreManagerScoreBoard v-if="showManagerBoard" />
      <template v-else-if="loading && !boards.length">
        <p class="fp-state">正在读取榜单数据…</p>
      </template>
      <template v-else-if="!boardOptions.length">
        <p class="fp-state">
          {{
            failed
              ? "榜单数据暂时取不到，请稍后重试。"
              : "暂无可展示的榜单数据。"
          }}
        </p>
      </template>
      <template v-else-if="activeBoard">
        <div class="fp-board__head">
          <span class="fp-board__title">{{ activeBoard.title }}</span>
          <span class="fp-board__desc">{{ activeBoard.description }}</span>
        </div>

        <div class="fp-table-wrap">
          <table class="fp-table">
            <thead>
              <tr>
                <th class="fp-table__rank" scope="col">#</th>
                <th class="fp-table__fund" scope="col">基金</th>
                <th class="fp-table__metric" scope="col">证据完备度</th>
                <th
                  v-for="column in columns"
                  :key="column.field"
                  :class="column.left ? 'fp-table__left' : 'fp-table__metric'"
                  scope="col"
                >
                  {{ column.label }}
                </th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="(row, index) in rows"
                :key="row.fund_code || `row-${index}`"
              >
                <td class="fp-table__rank">
                  <span class="fp-medal" :class="medalClass(row)">
                    {{ rankText(row) }}
                  </span>
                </td>
                <td class="fp-table__fund">
                  <button
                    type="button"
                    class="fp-fund"
                    @click="openFund(row.fund_code)"
                  >
                    <ProductDisplay
                      :name="row.fund_name || '—'"
                      :symbol="bareFundCode(row.fund_code)"
                    />
                  </button>
                </td>
                <td
                  class="fp-table__metric fp-num"
                  :title="completenessOf(row).title"
                >
                  {{ completenessOf(row).text }}
                </td>
                <template v-for="column in columns" :key="column.field">
                  <td v-if="column.kind === 'tags'" class="fp-table__left">
                    <span
                      v-for="name in tagList(row, column.field)"
                      :key="name"
                      class="fp-tag"
                    >
                      {{ name }}
                    </span>
                  </td>
                  <td
                    v-else
                    class="fp-table__metric fp-num"
                    :class="cellClass(row, column)"
                  >
                    {{ cellText(row, column) }}
                  </td>
                </template>
              </tr>
            </tbody>
          </table>
          <p v-if="!rows.length" class="fp-state">该榜单暂无数据。</p>
        </div>
      </template>

      <p v-if="!showManagerBoard" class="fp-disclaimer">{{ DISCLAIMER }}</p>
    </CardBlock>
  </div>
</template>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

/* 与 ExplorePanelSwitch / 其它档同宽同内边距：卡片左边缘对齐 Tab 文字，
   修「面板占满全屏、左边突出一块」的对齐问题（#1501 同款口径）。 */
.fp-layout {
  max-width: var(--layout-content-width);
  padding: var(--space-standard) 24px 16px;
  margin: 0 auto;

  @include bp.below("md") {
    padding: 16px 16px 12px;
  }
}

.fp-panel {
  /* 金银铜取自视觉稿；全仓暂无对应语义令牌，先收敛为组件局部变量，待设计系统补令牌后替换。 */
  --fp-medal-gold-bg: #f6e7c6;
  --fp-medal-gold-ink: #8a6a18;
  --fp-medal-silver-bg: #ece7e0;
  --fp-medal-bronze-bg: #f2dfce;
  --fp-medal-bronze-ink: #9a6636;

  &__head {
    display: flex;
    flex-wrap: wrap;
    gap: 12px;
    align-items: baseline;
  }

  &__asof {
    font-size: var(--text-label);
    color: var(--text-tertiary-ink);

    &.is-stale {
      color: var(--color-warning-ink);
    }
  }

  &__note {
    font-size: var(--text-label);
    color: var(--text-tertiary-ink);
  }

  &__switch {
    margin-top: var(--space-4);
    overflow-x: auto;
  }
}

/* 榜单名是「当前在看哪张榜」的轻提示，与 Tab 选中项呼应即可，
   不再用二级标题抢视觉；描述并列展示，去掉重复的免责尾巴（已由页脚承担）。 */
.fp-board__head {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: baseline;
  margin-top: var(--space-4);
}

.fp-board__title {
  font-size: var(--text-small);
  font-weight: 600;
  color: var(--text-secondary);
}

.fp-board__desc {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.fp-table-wrap {
  margin-top: var(--space-4);
  overflow-x: auto;
}

.fp-table {
  width: 100%;
  font-size: var(--text-small);

  th {
    padding: 10px;
    font-size: var(--text-label);
    font-weight: 600;
    color: var(--text-secondary);
    text-align: right;
    white-space: nowrap;
    background: var(--bg-muted);
    border-bottom: 1px solid var(--border-default);
  }

  td {
    padding: 12px 10px;
    text-align: right;
    white-space: nowrap;
    border-bottom: 1px solid var(--border-light);
  }

  tbody tr:hover {
    background: var(--bg-subtle);
  }

  th.fp-table__rank,
  td.fp-table__rank {
    width: 52px;
    text-align: center;
  }

  th.fp-table__fund,
  td.fp-table__fund {
    min-width: 270px;
    text-align: left;
  }

  th.fp-table__left,
  td.fp-table__left {
    text-align: left;
  }
}

.fp-num,
.fp-medal {
  font-variant-numeric: tabular-nums;
}

.fp-medal {
  display: inline-block;
  width: 22px;
  height: 22px;
  font-size: var(--text-label);
  font-weight: 700;
  line-height: 22px;
  color: var(--text-secondary);
  text-align: center;
  background: var(--bg-soft);
  border-radius: 50%;

  &--gold {
    color: var(--fp-medal-gold-ink);
    background: var(--fp-medal-gold-bg);
  }

  &--silver {
    background: var(--fp-medal-silver-bg);
  }

  &--bronze {
    color: var(--fp-medal-bronze-ink);
    background: var(--fp-medal-bronze-bg);
  }
}

/* 基金名走全站统一的 ProductDisplay（两行：名称 + # 裸码），
   与自选/持仓/账本同一形态；按钮只负责复位与 hover/focus，不再自造一套样式。 */
.fp-fund {
  padding: 0;
  font: inherit;
  text-align: left;
  cursor: pointer;
  background: transparent;
  border: none;

  :deep(.product-name) {
    transition: color 150ms ease;
  }

  &:hover :deep(.product-name) {
    color: var(--color-rise-ink);
  }

  &:focus-visible {
    outline: none;
    box-shadow: var(--focus-ring);
  }
}

.fp-tag {
  display: inline-block;
  padding: 1px 8px;
  margin-right: 6px;
  font-size: var(--text-label);
  color: var(--text-secondary);
  background: var(--bg-soft);
  border-radius: var(--radius-pill);
}

.fp-cell--up {
  color: var(--color-rise-ink);
}

.fp-cell--down {
  color: var(--color-fall-ink);
}

.fp-cell--neutral {
  color: var(--text-primary);
}

.fp-state {
  padding: 32px 0;
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
  text-align: center;
}

.fp-disclaimer {
  padding-top: var(--space-4);
  margin-top: var(--space-4);
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
  border-top: 1px solid var(--border-light);
}

@include bp.below("md") {
  .fp-table th.fp-table__fund,
  .fp-table td.fp-table__fund {
    min-width: 220px;
  }
}
</style>
