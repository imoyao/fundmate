<script setup lang="ts">
import { computed, ref } from "vue";
import BasisTip from "@/components/BasisTip/index.vue";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import type { ManagerCorrelationBlock } from "@/api/products";
import { buildCorrelationMatrixView, CORR_SHORT_MARK } from "../deepModel";

/**
 * 在管基金同质性（与投资复盘「持仓相关性」同口径：净值日收益 Pearson）。
 *
 * **相关性是强度不是好坏**：0.95 不等于「好」，0.4 也不等于「差」。
 * 故用中性墨色 / 品牌浅底递进，**不涂涨跌红绿**。
 *
 * 只展示基金名称而非 6 位代码；同基金 A/C 份额由后端排除，不互相对比。
 * 口径解释走标题与表头的 BasisTip 悬停，不在表格下方铺常驻文字。
 */
const props = defineProps<{ block: ManagerCorrelationBlock | null }>();

const TITLE_BASIS =
  "近 1 年累计净值日收益两两 Pearson 相关，共同交易日 ≥ 250 天才充分；同基金 A/C 份额不互相对比。相关系数高说明多只基金其实是同一只（买一只就够），低则可能是不同策略，也可能是挂名，需结合任职日期看。";
const MIN_DAYS_BASIS =
  "共同交易日不足 250 天标「样本不足」，数值照给但仅供参考；带 † 的格子即属此类。";

const VIEW_OPTIONS = [
  { label: "矩阵", value: "matrix" },
  { label: "列表", value: "list" }
] as const;

const viewMode = ref<"matrix" | "list">("matrix");
const view = computed(() => buildCorrelationMatrixView(props.block));
const shareGroups = computed(() => props.block?.share_class_groups ?? []);
const excludedText = computed(() =>
  shareGroups.value
    .map(
      g =>
        `${g.base_name}：保留 ${g.kept_code}，排除 ${g.excluded_codes.join(" / ")}（同基金不同份额）`
    )
    .join("；")
);
const truncated = computed(() => props.block?.truncated_funds ?? 0);
</script>

<template>
  <section class="dcorr">
    <div class="dcorr__head">
      <h4 class="dcorr__title">
        在管基金同质性
        <BasisTip :text="TITLE_BASIS" aria-label="在管基金同质性口径说明" />
      </h4>
      <SegmentedControl
        v-if="view.funds.length > 1"
        v-model="viewMode"
        size="small"
        :options="VIEW_OPTIONS"
        aria-label="同质性视图切换"
      />
    </div>

    <p v-if="!block?.available" class="dcorr__reason">
      {{ block?.reason || "暂无可比对的在管基金" }}
    </p>

    <template v-else>
      <div v-if="viewMode === 'matrix'" class="dcorr__matrix-wrap">
        <table class="detail-table dcorr__matrix">
          <thead>
            <tr>
              <th scope="col" class="dcorr__first-col">基金</th>
              <th
                v-for="fund in view.funds"
                :key="fund.code"
                scope="col"
                class="dcorr__col-head"
                :title="`${fund.name}（${fund.code}）`"
              >
                {{ fund.name }}
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in view.rows" :key="row.fund.code">
              <th
                scope="row"
                class="dcorr__row-head"
                :title="`${row.fund.name}（${row.fund.code}）`"
              >
                {{ row.fund.name }}
              </th>
              <td
                v-for="cell in row.cells"
                :key="cell.code"
                class="detail-table__num dcorr__cell"
                :class="`is-${cell.tone}`"
                :title="cell.title"
              >
                {{ cell.text }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div v-else class="dcorr__matrix-wrap">
        <table class="detail-table dcorr__list">
          <thead>
            <tr>
              <th scope="col">基金 A</th>
              <th scope="col">基金 B</th>
              <th scope="col" class="detail-table__num">
                相关系数
                <BasisTip
                  text="近 1 年累计净值日收益 Pearson 相关；同基金 A/C 份额不互相对比。"
                  aria-label="相关系数口径说明"
                />
              </th>
              <th scope="col">强度</th>
              <th scope="col" class="detail-table__num">
                共同交易日
                <BasisTip
                  :text="MIN_DAYS_BASIS"
                  aria-label="共同交易日口径说明"
                />
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="pair in view.pairs" :key="`${pair.a}-${pair.b}`">
              <td class="dcorr__name" :title="`${pair.nameA}（${pair.a}）`">
                {{ pair.nameA }}
              </td>
              <td class="dcorr__name" :title="`${pair.nameB}（${pair.b}）`">
                {{ pair.nameB }}
              </td>
              <td
                class="detail-table__num dcorr__cell"
                :class="`is-${pair.tone}`"
                :title="pair.title"
              >
                {{ pair.text }}
              </td>
              <td class="dcorr__name">{{ pair.strength }}</td>
              <td class="detail-table__num dcorr__name">{{ pair.days }} 天</td>
            </tr>
          </tbody>
        </table>
      </div>

      <ul class="dcorr__legend">
        <li class="is-high">ρ &gt; 0.9 高度同质</li>
        <li class="is-mid">0.6 ~ 0.9 部分重叠</li>
        <li class="is-low">ρ &lt; 0.6 差异明显</li>
        <li>{{ CORR_SHORT_MARK }} 样本不足（共同交易日 &lt; 250 天）</li>
      </ul>

      <p v-if="shareGroups.length" class="dcorr__meta">
        已排除 {{ shareGroups.length }} 组同基金份额（A/C）不互相对比
        <BasisTip :text="excludedText" aria-label="已排除份额明细" />
      </p>
      <p v-if="truncated" class="dcorr__meta">
        在管基金较多，仅取前 20 只计算（另有 {{ truncated }} 只未纳入）。
      </p>
    </template>
  </section>
</template>

<style lang="scss" scoped>
@use "../mgr-base";

.dcorr {
  margin-top: var(--space-5);
}

.dcorr__head {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  justify-content: space-between;
  margin-bottom: var(--space-2);
}

.dcorr__title {
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-primary);
}

.dcorr__reason {
  margin: 0;
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.dcorr__matrix-wrap {
  overflow-x: auto;
}

.dcorr__matrix,
.dcorr__list {
  width: 100%;
  font-size: var(--text-small);
}

.dcorr__first-col,
.dcorr__col-head,
.dcorr__row-head {
  max-width: 9em;
  overflow: hidden;
  text-overflow: ellipsis;
  color: var(--text-secondary);
  white-space: nowrap;
}

.dcorr__col-head {
  font-weight: 500;
  text-align: center;
}

.dcorr__row-head {
  font-weight: 500;
  text-align: left;
}

.dcorr__name {
  max-width: 11em;
  overflow: hidden;
  text-overflow: ellipsis;
  color: var(--text-secondary);
  white-space: nowrap;
}

.dcorr__cell {
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  text-align: center;

  &.is-high {
    color: var(--text-primary);
    background: var(--brand-100);
  }

  &.is-mid {
    color: var(--text-secondary);
    background: color-mix(in srgb, var(--brand-100) 45%, var(--bg-card));
  }

  &.is-low {
    color: var(--text-tertiary-ink);
  }

  &.is-self,
  &.is-none {
    color: var(--text-disabled);
    background: var(--bg-soft);
  }
}

.dcorr__legend {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-3);
  padding: 0;
  margin: var(--space-2) 0 0;
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
  list-style: none;

  .is-high {
    color: var(--text-primary);
  }

  .is-mid {
    color: var(--text-secondary);
  }
}

.dcorr__meta {
  margin: var(--space-1) 0 0;
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}
</style>
