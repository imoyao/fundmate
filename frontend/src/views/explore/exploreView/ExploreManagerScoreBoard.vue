<!-- frontend/src/views/explore/exploreView/ExploreManagerScoreBoard.vue -->
<!--
  探市「黑马候选」档内的「同类百分位」榜（2026-12-30 从「优选基金池」档迁来）：
  7 张榜（综合百分位 + 6 个能力维度）全部由后端按当前维度排好序、按同类前 20%
  （percent ≥ 80）过滤并截断；前端只呈现，不筛选、不排序、不自算总分。
  分项榜同时展示综合分，让「长腿将军」一眼可见。
-->
<script setup lang="ts">
import BasisTip from "@/components/BasisTip/index.vue";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import {
  MANAGER_SCORE_DIMENSIONS,
  boardCountText,
  formatRowScore,
  managerRoute,
  medalClass,
  scoreOf,
  scoreTitle,
  useManagerScoreBoard
} from "./useManagerScoreBoard";

defineOptions({ name: "ExploreManagerScoreBoard" });

const DISCLAIMER =
  "数据来源：华泰柏瑞基金经理评分（恒生聚源）· 仅供查看，不构成投资建议";
const PERCENTILE_TIP =
  "同类百分位：与全部同类基金经理相比的相对位置，数值越高越靠前；80 表示位于同类前 20%";

const {
  boards,
  asOf,
  stale,
  loading,
  failed,
  emptyMessage,
  activeKey,
  boardOptions,
  activeBoard,
  rows,
  load
} = useManagerScoreBoard();
</script>

<template>
  <div class="ms-board">
    <div class="ms-board__head">
      <span v-if="asOf" class="ms-board__asof" :class="{ 'is-stale': stale }">
        {{ stale ? `数据截至 ${asOf}` : `百分位更新于 ${asOf} · 月度刷新` }}
      </span>
      <span v-if="activeBoard" class="ms-board__note">
        {{ activeBoard.description }} · 按{{ activeBoard.title }}排序
        <BasisTip :text="PERCENTILE_TIP" />
      </span>
    </div>

    <div v-if="boardOptions.length" class="ms-board__switch">
      <SegmentedControl
        v-model="activeKey"
        :options="boardOptions"
        size="small"
        aria-label="同类百分位维度切换"
      />
    </div>

    <p v-if="loading && !boards.length" class="ms-state">正在读取同类百分位…</p>
    <p v-else-if="failed" class="ms-state">数据暂时取不到，请稍后重试</p>
    <p v-else-if="!activeBoard" class="ms-state">
      {{ emptyMessage || "暂无同类百分位数据" }}
    </p>
    <template v-else>
      <div class="ms-board__sub">
        <span class="ms-board__title">{{ activeBoard.title }}</span>
        <span class="ms-board__count">{{
          boardCountText(activeBoard.total, rows.length)
        }}</span>
      </div>

      <div class="ms-table-wrap">
        <table class="ms-table">
          <thead>
            <tr>
              <th class="ms-table__rank" scope="col">#</th>
              <th class="ms-table__manager" scope="col">基金经理</th>
              <th
                v-for="dim in MANAGER_SCORE_DIMENSIONS"
                :key="dim.key"
                class="ms-table__score"
                scope="col"
                :class="{ 'is-sorted': dim.key === activeKey }"
                :aria-sort="dim.key === activeKey ? 'descending' : undefined"
              >
                {{ dim.label }}
                <span
                  v-if="dim.key === activeKey"
                  class="ms-sorted-mark"
                  aria-hidden="true"
                  >↓</span
                >
              </th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="(row, index) in rows"
              :key="row.mgr_code || `row-${index}`"
            >
              <td class="ms-table__rank">
                <span class="ms-medal" :class="medalClass(index + 1)">{{
                  index + 1
                }}</span>
              </td>
              <td class="ms-table__manager">
                <RouterLink
                  v-if="managerRoute(row.mgr_code)"
                  class="ms-name ms-link"
                  :to="managerRoute(row.mgr_code)"
                >
                  {{ row.manager_name || "未知经理" }}
                </RouterLink>
                <span v-else class="ms-name">{{
                  row.manager_name || "未知经理"
                }}</span>
                <span v-if="row.company_name" class="ms-company">{{
                  row.company_name
                }}</span>
              </td>
              <td
                v-for="dim in MANAGER_SCORE_DIMENSIONS"
                :key="dim.key"
                class="ms-table__score ms-num"
                :class="{
                  'is-sorted': dim.key === activeKey,
                  'is-missing': scoreOf(row, dim.key) === null
                }"
                :title="scoreTitle(row, dim.key)"
              >
                {{ formatRowScore(row, dim.key) }}
              </td>
            </tr>
          </tbody>
        </table>
        <p v-if="!rows.length" class="ms-state">该榜单暂无数据。</p>
      </div>
    </template>

    <button v-if="failed" type="button" class="ms-reload" @click="load">
      重新读取
    </button>

    <p class="ms-disclaimer">{{ DISCLAIMER }}</p>
  </div>
</template>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

.ms-board {
  /* 金银铜取自视觉稿；全仓暂无对应语义令牌，先收敛为组件局部变量（不再依赖宿主面板），
     待设计系统补令牌后替换。 */
  --ms-medal-gold-bg: #f6e7c6;
  --ms-medal-gold-ink: #8a6a18;
  --ms-medal-silver-bg: #ece7e0;
  --ms-medal-bronze-bg: #f2dfce;
  --ms-medal-bronze-ink: #9a6636;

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
    display: inline-flex;
    gap: 2px;
    align-items: center;
    font-size: var(--text-label);
    color: var(--text-tertiary-ink);
  }

  &__switch {
    margin-top: var(--space-4);
    overflow-x: auto;
  }

  &__sub {
    display: flex;
    gap: 8px;
    align-items: baseline;
    margin-top: var(--space-4);
  }

  &__title {
    font-size: var(--text-small);
    font-weight: 600;
    color: var(--text-secondary);
  }

  &__count {
    font-size: var(--text-label);
    font-variant-numeric: tabular-nums;
    color: var(--text-tertiary-ink);
  }
}

.ms-table-wrap {
  margin-top: var(--space-4);
  overflow-x: auto;
}

.ms-table {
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

  th.ms-table__rank,
  td.ms-table__rank {
    width: 52px;
    text-align: center;
  }

  th.ms-table__manager,
  td.ms-table__manager {
    min-width: 150px;
    text-align: left;
  }

  /* 当前排序列：表头品牌色 + 整列浅品牌底，扫一眼就能看出「靠哪一腿进榜」。 */
  th.is-sorted {
    color: var(--brand-700);
    background: var(--brand-100);
  }

  td.is-sorted {
    background: var(--brand-100);
  }
}

.ms-sorted-mark {
  margin-left: 2px;
  font-size: var(--text-label);
}

.ms-name,
.ms-company {
  display: block;
}

.ms-link {
  color: var(--brand-ink);
  text-decoration: none;
  text-underline-offset: 2px;

  &:hover {
    text-decoration: underline;
  }

  &:focus-visible {
    outline: none;
    box-shadow: var(--focus-ring);
  }
}

.ms-company {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.ms-num {
  font-variant-numeric: tabular-nums;
}

.ms-table td.is-missing {
  color: var(--text-disabled);
}

.ms-medal {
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

  /* 金银铜用本组件星标定义的 `--ms-medal-*` 局部变量，不再借宿主面板的 `--fp-medal-*`。 */
  &.ms-medal--gold {
    color: var(--ms-medal-gold-ink);
    background: var(--ms-medal-gold-bg);
  }

  &.ms-medal--silver {
    background: var(--ms-medal-silver-bg);
  }

  &.ms-medal--bronze {
    color: var(--ms-medal-bronze-ink);
    background: var(--ms-medal-bronze-bg);
  }
}

.ms-state {
  padding: 32px 0;
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
  text-align: center;
}

.ms-reload {
  padding: 6px 14px;
  margin-top: var(--space-4);
  font-size: var(--text-label);
  color: var(--text-secondary);
  cursor: pointer;
  background: var(--bg-soft);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-pill);
}

.ms-disclaimer {
  padding-top: var(--space-4);
  margin-top: var(--space-4);
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
  border-top: 1px solid var(--border-light);
}

@include bp.below("md") {
  .ms-table th.ms-table__manager,
  .ms-table td.ms-table__manager {
    min-width: 110px;
  }
}
</style>
