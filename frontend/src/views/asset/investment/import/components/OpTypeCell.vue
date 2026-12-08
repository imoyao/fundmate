<script setup lang="ts">
import { computed } from "vue";
import { useImportWizardContext } from "../composables/useImportWizardContext";
import type { PreviewRow } from "../composables/previewRow";
import { markHashStale } from "../composables/previewRow";
import { ASSET_TYPE_LABELS } from "@/constants/assetType";

const props = defineProps<{ row: PreviewRow }>();

const { getTypeColor } = useImportWizardContext();

/**
 * 场所切换只对**场内外都能买**的品种开放（#1662）。
 *
 * 为什么放在「操作类型」列而不是单开一列：LOF 的「场外申购 / 场内买入」不是产品属性，
 * 而是**操作属性**——同一个 160222，场外申购落裸码 `160222`、场内买入落 `SZ160222`，
 * 两者是不同的交易路径。而本列对 fund 行本来就不显示类型标签（见下），104px 里只有
 * 「申购」两字，正好有位置放一枚可点的场所徽标，不必动列数（列宽预算 1060px 是硬的，
 * 加一列会把整表顶成横向滚动，见 feeColumnLayout.spec.ts）。
 *
 * 为什么只对 fund / money_fund 开放：stock / etf / bond 只可能场内撮合，给出场外选项
 * 等于让用户制造一条不可能的交易；真正两栖的只有场外公募（含 LOF）与场内货基。
 */
const venuePickable = computed(
  () => props.row.type === "fund" || props.row.type === "money_fund"
);

const venueLabel = computed(() => {
  if (props.row.venue === "EXCHANGE") return "场内";
  if (props.row.venue === "OTC") return "场外";
  return "—";
});

/**
 * 改写行的场所。落库形态由它决定（后端 `resolve_venue` → `normalize_by_venue`），
 * 所以身份字段被动过 —— 旧指纹按原 symbol 算，必须作废（`markHashStale`），
 * 否则同一笔流水重导会算出一个撞不上库内行的 hash、被当成新行重复入库。
 */
function onVenueChange(value: string | number | object) {
  const next = String(value);
  if (next === props.row.venue) return;
  // eslint-disable-next-line vue/no-mutating-props
  props.row.venue = next;
  markHashStale(props.row);
}
</script>

<template>
  <div class="op-type-cell">
    <span class="op-type-label">{{ row.op_type_label || "--" }}</span>
    <el-dropdown v-if="venuePickable" trigger="click" @command="onVenueChange">
      <button
        type="button"
        class="venue-badge"
        :class="{
          'venue-badge--exchange': row.venue === 'EXCHANGE',
          'venue-badge--unknown': !row.venue
        }"
        :title="`交易场所：${venueLabel}。点击切换——场外（申赎）落裸码，场内（买卖）落带交易所前缀的代码`"
        :aria-label="`交易场所：${venueLabel}，点击切换`"
      >
        {{ venueLabel }}<span class="venue-caret" aria-hidden="true">▾</span>
      </button>
      <template #dropdown>
        <el-dropdown-menu>
          <el-dropdown-item command="OTC" :disabled="row.venue === 'OTC'"
            >场外 · 申购赎回（裸码）</el-dropdown-item
          >
          <el-dropdown-item
            command="EXCHANGE"
            :disabled="row.venue === 'EXCHANGE'"
            >场内 · 买卖撮合（带前缀）</el-dropdown-item
          >
        </el-dropdown-menu>
      </template>
    </el-dropdown>
    <el-tag
      v-if="!row.is_merged && row.type !== 'fund'"
      :color="getTypeColor(row.type)"
      size="small"
      class="type-tag-inline"
      >{{ ASSET_TYPE_LABELS[row.type] || row.type || "未知" }}
    </el-tag>
  </div>
</template>

<style scoped>
.op-type-cell {
  display: flex;

  /* #2836：允许折行。104px 下「现金分红 + 可转债」这类组合放不下，标签会被
     单元格裁成「可转」——资产类型直接丢失。加宽列会把总宽顶出预算
     （1060px，见 feeColumnLayout.spec.ts），而产品列本来就是「名称 / 代码」
     两行结构，这里跟着折到第二行反而与它对齐，行高也不变（仍由产品列决定）。
     gap 拆开行列：行间距 2px，列间距 6px。 */
  flex-wrap: wrap;
  gap: 2px 6px;
  align-items: center;
}

.op-type-label {
  font-size: var(--text-label);
  color: var(--text-primary);
  white-space: nowrap;
}

/* 场所徽标：用 <button> 承载点击（键盘可达：原生 button 免费拿到 Enter/Space 与
   焦点环，与 ProductCell 里打新代码补全同体例）。视觉上压成小标签，
   dashed 边框说明「这是可改的」——实线会被读成既成事实。 */
.venue-badge {
  display: inline-flex;
  gap: 2px;
  align-items: center;
  height: 20px;
  padding: 0 6px;
  font-family: inherit;
  font-size: var(--text-label);
  line-height: 20px;
  color: var(--text-tertiary-ink);
  white-space: nowrap;
  cursor: pointer;
  background: none;
  border: 1px dashed var(--text-tertiary-ink);
  border-radius: 4px;
}

.venue-badge:hover {
  color: var(--text-primary);
  border-color: var(--text-primary);
}

.venue-badge--exchange {
  color: var(--el-color-primary);
  border-color: var(--el-color-primary);
}

.venue-badge--unknown {
  opacity: 0.6;
}

.venue-caret {
  font-size: var(--text-label);
  line-height: 1;
}

.type-tag-inline {
  height: 20px;
  padding: 0 6px;
  font-size: var(--text-label);
  line-height: 20px;
  color: var(--text-inverse);
  border: none;
}
</style>
