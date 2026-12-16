<!-- frontend/src/views/explore/exploreView/ExploreFundPoolPanel.vue -->
<!--
  探市「基金池优选」档（免登录）。只呈现第三方已算好的公开榜单：不自行计算，也不造数。
  榜单 key 与字段口径以 /api/market/fund-pool/ 为准；切榜即切列，不画上游没有的指标。
-->
<script setup lang="ts">
import CardBlock from "@/components/CardBlock/index.vue";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import {
  cellClass,
  cellText,
  medalClass,
  rankText,
  tagList,
  useFundPool
} from "./useFundPool";

defineOptions({ name: "ExploreFundPoolPanel" });

const DISCLAIMER = "数据来源：见基行事公开榜单 · 仅供查看，不构成投资建议";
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
</script>

<template>
  <CardBlock class="fp-panel">
    <div class="fp-panel__head">
      <h2 class="fp-panel__title">基金池优选</h2>
      <span v-if="asOf" class="fp-panel__asof" :class="{ 'is-stale': stale }">
        {{ stale ? `数据截至 ${asOf}` : `榜单净值日期 ${asOf} · 每日更新` }}
      </span>
    </div>

    <div class="fp-panel__switch">
      <SegmentedControl
        v-model="activeKey"
        :options="boardOptions"
        aria-label="基金池榜单切换"
      />
    </div>

    <p class="fp-notice">
      <span class="fp-notice__icon" aria-hidden="true">i</span>
      综合统计基金出现在各榜单的次数，仅供查看，不构成投资建议。
    </p>

    <template v-if="loading && !boards.length">
      <p class="fp-state">正在读取榜单数据…</p>
    </template>
    <template v-else-if="!boardOptions.length">
      <p class="fp-state">
        {{
          failed ? "榜单数据暂时取不到，请稍后重试。" : "暂无可展示的榜单数据。"
        }}
      </p>
    </template>
    <template v-else-if="activeBoard">
      <div class="fp-board__head">
        <h3 class="fp-board__title">{{ activeBoard.title }}</h3>
        <span class="fp-board__desc">{{ activeBoard.description }}</span>
      </div>

      <div class="fp-table-wrap">
        <table class="fp-table">
          <thead>
            <tr>
              <th class="fp-table__rank" scope="col">#</th>
              <th class="fp-table__fund" scope="col">基金</th>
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
                  class="fp-fund__name"
                  @click="openFund(row.fund_code)"
                >
                  {{ row.fund_name || "—" }}
                </button>
                <span v-if="row.fund_code" class="fp-fund__code">
                  {{ row.fund_code }}
                </span>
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

    <p class="fp-disclaimer">{{ DISCLAIMER }}</p>
  </CardBlock>
</template>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

.fp-panel {
  /* 金银铜取自视觉稿；全仓暂无对应语义令牌，先收敛为组件局部变量，待设计系统补令牌后替换。 */
  --fp-medal-gold-bg: #f6e7c6;
  --fp-medal-gold-ink: #8a6a18;
  --fp-medal-silver-bg: #ece7e0;
  --fp-medal-bronze-bg: #f2dfce;
  --fp-medal-bronze-ink: #9a6636;

  &__head {
    display: flex;
    gap: 12px;
    align-items: baseline;
    flex-wrap: wrap;
  }

  &__title {
    font-size: var(--text-heading);
    font-weight: 700;
    color: var(--text-primary);
  }

  &__asof {
    font-size: var(--text-label);
    color: var(--text-tertiary-ink);

    &.is-stale {
      color: var(--color-warning-ink);
    }
  }

  &__switch {
    margin-top: var(--space-4);
    overflow-x: auto;
  }
}

.fp-board__head {
  display: flex;
  gap: 10px;
  align-items: baseline;
  flex-wrap: wrap;
  margin-top: var(--space-5);
}

.fp-board__title {
  font-size: var(--text-body);
  font-weight: 700;
  color: var(--text-primary);
}

.fp-board__desc {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.fp-notice {
  display: flex;
  gap: 9px;
  align-items: flex-start;
  margin-top: var(--space-4);
  padding: 11px 14px;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--color-info-ink);
  background: var(--color-info-10);
  border-radius: var(--radius-sm);

  &__icon {
    flex: 0 0 auto;
    width: 16px;
    height: 16px;
    font-size: var(--text-label);
    font-weight: 700;
    line-height: 14px;
    text-align: center;
    border: 1px solid var(--color-info);
    border-radius: 50%;
  }
}

.fp-table-wrap {
  margin-top: var(--space-4);
  overflow-x: auto;
}

.fp-table {
  width: 100%;
  font-size: var(--text-small);
  border-collapse: collapse;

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
.fp-medal,
.fp-fund__code {
  font-variant-numeric: tabular-nums;
}

.fp-medal {
  display: inline-block;
  width: 22px;
  height: 22px;
  font-size: var(--text-label);
  font-weight: 700;
  line-height: 22px;
  text-align: center;
  color: var(--text-secondary);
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

.fp-fund__name {
  padding: 0 0 1px;
  font: inherit;
  font-weight: 600;
  color: var(--text-primary);
  cursor: pointer;
  background: transparent;
  border: none;
  border-bottom: 1px dashed var(--border-default);

  &:hover {
    color: var(--color-rise-ink);
    border-bottom-color: var(--color-rise-ink);
  }

  &:focus-visible {
    outline: none;
    box-shadow: var(--focus-ring);
  }
}

.fp-fund__code {
  margin-left: 8px;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.fp-tag {
  display: inline-block;
  margin-right: 6px;
  padding: 1px 8px;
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
  margin-top: var(--space-4);
  padding-top: var(--space-4);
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
