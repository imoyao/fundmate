<script setup lang="ts">
// 逐条修正抽屉（#3643 后续）。
//
// 为什么从内联面板挪进抽屉：180px 高的内联面板里塞不下「标题 + 说明 + 两个输入框 +
// 按钮」的卡片，输入框被压到 132px 宽且随面板滚动，用户根本没法输入。内联面板
// 只保留分类批量分区（一键动作），需要逐条填写的卡片统一进本抽屉：560px 宽、
// 整屏高度、默认尺寸输入框，与「匹配产品代码」抽屉同一套交互语言。
import { computed, reactive } from "vue";
import { useImportWizardContext } from "../composables/useImportWizardContext";
import type { PreviewRow } from "../composables/previewRow";
import BatchFixCard from "./BatchFixCard.vue";
import { singleScopeLabelOf, type CardDraft } from "./batchFixPanelModel";

const {
  showFixDrawer,
  fixModeOverride,
  singleFixScope,
  singleFixRows,
  applyManualFill,
  batchFillCode,
  batchFixAmount,
  skipCategory,
  getCategoryTagType
} = useImportWizardContext();

const drawerTitle = computed(
  () =>
    `逐条修正 — ${singleScopeLabelOf(singleFixScope.value)}（${singleFixRows.value.length} 条）`
);

const singleResolvedHint = computed(() => singleFixRows.value.length === 0);

/** 草稿按 `_rowKey` 懒建，点「应用」才写回行数据；本组件在抽屉打开期间常驻 */
const cardDrafts = reactive<Record<string, CardDraft>>({});

function draftFor(row: PreviewRow): CardDraft {
  if (!cardDrafts[row._rowKey]) {
    cardDrafts[row._rowKey] = { quantity: "", price: "", code: "" };
  }
  return cardDrafts[row._rowKey];
}

function updateDraft(row: PreviewRow, field: keyof CardDraft, value: string) {
  draftFor(row)[field] = value;
}

function applyCardCode(row: PreviewRow) {
  batchFillCode([row], draftFor(row).code);
}

function applyCardFill(row: PreviewRow) {
  const draft = draftFor(row);
  applyManualFill(row, { quantity: draft.quantity, price: draft.price });
}

function backToBatch() {
  fixModeOverride.value = null;
  singleFixScope.value = "all";
  showFixDrawer.value = false;
}
</script>

<template>
  <el-drawer
    v-model="showFixDrawer"
    :title="drawerTitle"
    size="560px"
    direction="rtl"
    destroy-on-close
  >
    <div class="bfd-body" data-fix-drawer>
      <div v-if="fixModeOverride === 'single'" class="bfd-top">
        <span class="bfd-top-hint">
          正在逐条处理该分区的问题行；输入后点【应用】生效
        </span>
        <el-button size="small" @click="backToBatch">返回分类批量</el-button>
      </div>

      <p v-if="singleResolvedHint" class="bf-empty">
        该范围内的问题已全部处理，可关闭本面板回表格核对
      </p>

      <div v-else class="bf-cards">
        <BatchFixCard
          v-for="{ row, section } in singleFixRows"
          :key="row._rowKey"
          :row="row"
          :section="section"
          :draft="draftFor(row)"
          :tag-type="getCategoryTagType(section)"
          @update-draft="
            payload => updateDraft(row, payload.field, payload.value)
          "
          @apply-code="applyCardCode(row)"
          @apply-fill="applyCardFill(row)"
          @fix-amount="batchFixAmount([row])"
          @skip="skipCategory([row])"
        />
      </div>
    </div>
  </el-drawer>
</template>

<style scoped>
.bfd-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 0 4px 16px;
}

.bfd-top {
  display: flex;
  gap: 8px;
  align-items: center;
  justify-content: space-between;
  padding: 8px 10px;
  background: var(--bg-subtle);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
}

.bfd-top-hint {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.bf-cards {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.bf-empty {
  padding: 12px;
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}
</style>
