<script setup lang="ts">
import type { OcrTxnRow, OcrRecognizeMeta } from "@/api/ocr";
import type { AssetSearchItem } from "@/composables/useAssetSearch";
import CodeMatchSelect from "./CodeMatchSelect.vue";
import {
  duplicateRowsNoticeOf,
  truncationNoticeOf,
  type PreviewRow
} from "./recognizerImportModel";

defineProps<{
  rows: PreviewRow[];
  scenario: "txn_import" | "holding_import";
  /** 后端识别元信息：total/returned/truncated + 重复提示 */
  meta?: OcrRecognizeMeta;
}>();

const emit = defineEmits<{
  /** 用户在缺码行选中一只标的：父层负责批量回填并标记哈希需重算 */
  (
    e: "code-selected",
    payload: { row: PreviewRow; asset: AssetSearchItem }
  ): void;
}>();
</script>

<template>
  <!-- 识别结果预览（逐行核对，不自动入库，见 #935 必带兜底） -->
  <div class="result-section">
    <div class="result-head">
      识别到 {{ rows.length }} 条，核对无误后「确认进草稿」
    </div>
    <p
      v-if="truncationNoticeOf(rows.length, meta)"
      class="result-truncated"
      role="status"
    >
      {{ truncationNoticeOf(rows.length, meta) }}
    </p>
    <!-- 已入库重复行常驻汇总：逐行「重复」标签藏在横滚表格末尾，核对时容易漏看。
         与识别完成的 toast 同源（duplicateRowsNoticeOf），一闪一常驻两处都在。 -->
    <p
      v-if="duplicateRowsNoticeOf(rows)"
      class="result-truncated result-duplicate"
      role="status"
    >
      {{ duplicateRowsNoticeOf(rows) }}
    </p>
    <div class="preview-scroll">
      <!-- table-col-allow: 10 列合计 1140 > 720 弹窗，已横滚，名称列只取自身 min-width 120（#3210） -->
      <el-table :data="rows" size="small" stripe class="preview-table">
        <el-table-column label="代码" width="180">
          <template #default="{ row }">
            <span v-if="row.symbol" class="preview-code">{{ row.symbol }}</span>
            <CodeMatchSelect
              v-else
              :model-value="row.symbol"
              @select="
                asset =>
                  emit('code-selected', { row: row as PreviewRow, asset })
              "
            />
          </template>
        </el-table-column>
        <el-table-column label="名称" prop="name" min-width="120" />
        <template v-if="scenario === 'txn_import'">
          <el-table-column label="操作" width="90">
            <template #default="{ row }">
              {{ (row as OcrTxnRow).op_type_label || row.op_type }}
            </template>
          </el-table-column>
          <el-table-column
            label="数量"
            prop="quantity"
            width="100"
            align="right"
          />
          <el-table-column
            label="金额"
            prop="amount"
            width="110"
            align="right"
          />
          <el-table-column label="日期" prop="trade_date" width="120" />
        </template>
        <template v-else>
          <el-table-column
            label="份额"
            prop="quantity"
            width="110"
            align="right"
          />
          <el-table-column
            label="成本"
            prop="price"
            width="100"
            align="right"
          />
          <el-table-column label="快照日" prop="snapshot_date" width="120" />
        </template>
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag v-if="row.is_duplicate" size="small" type="warning"
              >重复</el-tag
            >
            <el-tag v-else-if="row.error" size="small" type="danger"
              >错误</el-tag
            >
            <el-tag v-else-if="!row.symbol" size="small" type="warning"
              >待补代码</el-tag
            >
            <el-tag v-else size="small" type="success">可入库</el-tag>
          </template>
        </el-table-column>
      </el-table>
    </div>
  </div>
</template>

<style scoped lang="scss">
.result-section {
  margin-top: var(--space-5);
}

.result-head {
  margin-bottom: var(--space-3);
  font-size: var(--text-small);
  font-weight: 500;
  color: var(--text-primary);
}

.result-truncated {
  padding: var(--space-2) var(--space-3);
  margin: 0 0 var(--space-3);
  font-size: var(--text-small);
  color: var(--text-primary);
  background: var(--bg-soft);
  border-left: 3px solid var(--color-warning, var(--brand-solid));
  border-radius: var(--radius-md);
}

.result-duplicate {
  border-left-color: var(--color-warning, var(--brand-solid));
}

.preview-scroll {
  max-height: 280px;
  overflow-y: auto;
}

.preview-code {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}
</style>
