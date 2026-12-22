<template>
  <!-- 域 E 处理动作（从 ReconItemAction 抽出，守 400 行体量门禁）：只服务红利税一条，
       复用 DomainEDividendTaxTable 里的同一 RecordTaxDialog。 -->
  <div class="tax-item-action">
    <p class="tax-item-action__lead">{{ item.summary }}</p>
    <div v-if="taxPending" class="tax-item-action__buttons">
      <el-button type="primary" plain @click="taxVisible = true">
        补记这笔税
      </el-button>
      <el-button text :loading="taxAcking" @click="ackTax">
        确认无需记账
      </el-button>
    </div>
    <p v-else class="tax-item-action__hint">
      红利税不会超过税前分红的
      20%，这笔更像别的品种的费用，对照交割单核对是否记错品种。
    </p>
    <RecordTaxDialog
      v-model="taxVisible"
      :item="taxRow"
      @recorded="emit('refresh')"
    />
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import type { DividendTaxPendingItem } from "@/api/reconciliation";
import type { ReconQueueItem } from "../utils/reconQueue";
import { useReconTaxAck } from "../composables/useReconTaxAck";
import RecordTaxDialog from "./RecordTaxDialog.vue";

defineOptions({ name: "TaxItemActionPanel" });

const props = defineProps<{
  item: ReconQueueItem;
  taxRow: DividendTaxPendingItem;
}>();

const emit = defineEmits<{ refresh: [] }>();

const taxRowRef = computed(() => props.taxRow);
const { taxPending, taxVisible, taxAcking, ackTax } = useReconTaxAck(
  taxRowRef,
  () => emit("refresh")
);
</script>

<style scoped>
.tax-item-action__lead {
  margin: 0 0 10px;
  font-size: var(--text-small);
  line-height: 1.7;
  color: var(--text-secondary);
}

.tax-item-action__buttons {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.tax-item-action__hint {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}
</style>
