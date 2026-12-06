<!--
  SellGapDialog · 卖出前兜底确认（D152 第 4 点）

  为什么需要这个框：导入的卖出行在场内没有对应份额，而**同账本同码**的场外却有余额，
  说明中间那道转托管大概率没记。四道门都只是必要条件，所以只能「收窄 + 让用户确认」，
  不能自动补腿——「场外底仓 + 场内漏记买入」同样满足四门。

  确认后由父层调真实转托管接口补两腿（日期可改），份额到场内后再提交导入：
  孤儿从机制上消失，而不是事后回补。
-->
<template>
  <el-dialog
    :model-value="visible"
    title="这些卖出是从场外转过来的吗？"
    :width="'var(--dialog-width-wide, 640px)'"
    destroy-on-close
    :close-on-click-modal="false"
    @update:model-value="onVisibleChange"
  >
    <p class="sell-gap-lead">
      以下卖出在场内没有对应份额，但场外账户有同码余额。若确实是「场外申购 →
      转托管 →
      场内卖出」，先补记转托管再导入，卖出才有份额可扣；否则照原样导入会落成孤儿流水。
    </p>

    <el-table :data="proposals" size="small" class="sell-gap-table">
      <el-table-column label="标的" min-width="150">
        <template #default="{ row }">
          <span class="sell-gap-symbol">{{ row.exchange_symbol }}</span>
          <span class="sell-gap-name">{{ row.name }}</span>
        </template>
      </el-table-column>
      <el-table-column label="卖出" min-width="90" align="right">
        <template #default="{ row }">{{ row.sell_quantity }}</template>
      </el-table-column>
      <el-table-column label="场内缺口" min-width="100" align="right">
        <template #default="{ row }">{{ row.gap }}</template>
      </el-table-column>
      <el-table-column label="场外可转" min-width="110" align="right">
        <template #default="{ row }">{{ row.otc_quantity }}</template>
      </el-table-column>
      <el-table-column label="到账日" width="160">
        <template #default="{ $index }">
          <el-date-picker
            v-model="localDates[$index]"
            type="date"
            size="small"
            value-format="YYYY-MM-DD"
            :clearable="false"
            style="width: 100%"
          />
        </template>
      </el-table-column>
    </el-table>

    <p v-if="shortTotal > 0" class="sell-gap-warn">
      场外余额不足：转完之后仍有
      {{ shortTotal }} 份没有来源，这部分卖出会落孤儿。
    </p>

    <template #footer>
      <div class="sell-gap-actions">
        <el-button @click="emit('proceed')">
          照原样导入（不补转托管）
        </el-button>
        <el-button
          type="primary"
          :loading="submitting"
          @click="emit('confirm', localDates)"
        >
          先补转托管，再导入
        </el-button>
      </div>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import type { SellGapProposal } from "@/api/importer";

const props = defineProps<{
  visible: boolean;
  proposals: SellGapProposal[];
  submitting?: boolean;
}>();

const emit = defineEmits<{
  /** 用户关掉弹窗（X / ESC）：本次不导入 */
  abort: [];
  /** 用户点「先补转托管，再导入」：带上逐条到账日 */
  confirm: [dates: string[]];
  /** 用户点「照原样导入」：不补腿，继续落库 */
  proceed: [];
}>();

/**
 * 关闭只有一种来源（X / ESC，遮罩点击已禁用）⇒ 一律按「不导入」处理。
 * 两个按钮各自 emit 明确动作，不走 update:visible，避免「关掉 = 同意」的歧义。
 */
function onVisibleChange(value: boolean) {
  if (!value) emit("abort");
}

/**
 * 到账日草稿（与 proposals 同序）。
 *
 * 子组件自己持有，不用 v-model 回写 prop 数组：日期是「弹窗内的临时决定」，
 * 真正生效要等用户点确认；回写父层会让「关掉弹窗后日期却已被改」变成事实。
 */
const localDates = ref<string[]>([]);
watch(
  () => props.proposals,
  items => {
    localDates.value = items.map(it => it.suggested_transfer_date);
  },
  { immediate: true }
);

const shortTotal = computed(() =>
  props.proposals.reduce((sum, it) => sum + (it.short_by || 0), 0)
);
</script>

<style scoped>
.sell-gap-lead {
  margin: 0 0 12px;
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.sell-gap-table {
  margin-bottom: 12px;
}

.sell-gap-symbol {
  margin-right: 8px;
  font-variant-numeric: tabular-nums;
}

.sell-gap-name {
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}

.sell-gap-warn {
  margin: 0;
  font-size: var(--text-small);
  color: var(--color-warning, var(--color-danger));
}

.sell-gap-actions {
  display: flex;
  gap: 8px;
  justify-content: flex-end;
}
</style>
