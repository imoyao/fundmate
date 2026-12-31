<template>
  <!-- 补建已清仓持仓历史项（#3962）：从首屏卡片折进「已处理」段后的抽屉动作区 -->
  <div class="sca">
    <div class="sca__buttons">
      <el-button v-if="ledgerRoute" type="primary" plain @click="goLedger">
        去该账本查看
      </el-button>
      <el-button
        v-if="row.undoable"
        type="danger"
        plain
        @click="emit('settleUndo', row)"
      >
        撤销这次补建
      </el-button>
    </div>
    <p v-if="!row.undoable" class="sca__hint">
      无法撤销：{{ row.undo_block_reason || "该持仓已发生变化" }}
    </p>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { useRouter } from "vue-router";
import type { SettleClearedHistoryItem } from "@/api/reconciliation";
import { settleClearedLedgerRoute } from "../utils/settleClearedTrail";

defineOptions({ name: "SettleClearedAction" });

const props = defineProps<{ row: SettleClearedHistoryItem }>();
const emit = defineEmits<{ settleUndo: [item: SettleClearedHistoryItem] }>();
const router = useRouter();

const ledgerRoute = computed(() =>
  settleClearedLedgerRoute(props.row.ledger_id, props.row.symbol)
);

function goLedger(): void {
  const route = ledgerRoute.value;
  if (route) void router.push(route);
}
</script>

<style scoped>
.sca {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.sca__buttons {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  justify-content: flex-end;
}

.sca__hint {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}
</style>
