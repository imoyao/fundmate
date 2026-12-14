<script setup lang="ts">
import { useImportWizardContext } from "../composables/useImportWizardContext";
import type { PreviewRow } from "../composables/previewRow";

defineProps<{ row: PreviewRow }>();

const {
  isRowSelected,
  isRowBlocked,
  handleRowCheckboxChange,
  selectedLedgerLinkedCash
} = useImportWizardContext();
</script>

<template>
  <!-- 2026-12-14：疑似重复行一律不可勾选、不可导入。用户明确要求「重复的直接
       拦住，不可以处理」——关掉 #1882 的手动勾选逃生门。tooltip 说明重复原因，
       让「为什么这行不能导」当场可见，而不是提交后才在后台静默拦下。 -->
  <el-tooltip
    v-if="row.is_duplicate"
    :content="
      row.duplicate_reason === 'hash'
        ? '该笔与已有记录完全一致，不会重复入账'
        : '该笔与已有记录疑似重复（同账户/标的/日期/金额），不会重复入账'
    "
    placement="top"
  >
    <el-checkbox :model-value="false" disabled />
  </el-tooltip>
  <!-- #2836：被配对规则消费的行（如兑付附带的「股份转出」）不入账，不可勾选。
       它必须还看得见——凭空消失会让用户怀疑数据丢了；也正因为看得见，
       才需要把「为什么不入账」写在 tooltip 里。 -->
  <el-tooltip
    v-if="row.consumed_by"
    content="该行效果已由同日的债券兑付覆盖（兑付本身已清仓），无需重复入账"
    placement="top"
  >
    <el-checkbox :model-value="false" disabled />
  </el-tooltip>
  <!-- #2281：转账行条件放开——已关联现金账户才可勾；未关联禁用并指路横幅。 -->
  <!-- #2838：这里原先还有一枚每行一次的「可导入」徽章，已移除。勾选列只有
       50px，徽章必然折到第二行、再被截成「可导…」；而它要说的「转账行能导」
       已被三处同义重复表达：状态列的「正常」、这个可勾的复选框本身、页顶横幅。
       批量层面改由摘要卡「含 N 条银证转账」旁的「全选」承担。 -->
  <el-tooltip
    v-else-if="row.is_cash_transfer && !selectedLedgerLinkedCash"
    content="请先关联现金账户（见页面上方提示）"
    placement="top"
  >
    <el-checkbox :model-value="false" disabled />
  </el-tooltip>
  <!-- #2281 已关联可勾；2026-11-08 起默认勾选（导入完整性取向）。
       这枚 tooltip 是 #2281 方案第 5 条的另一半——「已关联：默认勾选的
       理由与退出口」。原先已关联分支是裸 checkbox，「正常」状态列 + 空勾选框
       的组合没有任何行级解释，用户只能靠猜。 -->
  <el-tooltip
    v-else-if="row.is_cash_transfer"
    content="已默认勾选：导入后将在关联的现金账户生成对应流水（银行↔证券两本账配平）；不需要导这笔可取消勾选"
    placement="top"
  >
    <el-checkbox
      :model-value="isRowSelected(row)"
      @change="(val: boolean) => handleRowCheckboxChange(row, val)"
    />
  </el-tooltip>
  <el-checkbox
    v-else
    :model-value="isRowSelected(row)"
    :disabled="Boolean(row.error) || isRowBlocked(row)"
    @change="(val: boolean) => handleRowCheckboxChange(row, val)"
  />

  <!-- #2836：「待确认」（推算行）与「待补全」原先一枚在这里、一枚在状态列并排出现，
       勾选列本来只有 50px，两枚标签把它撑得歪斜。标签属于「这行是什么状态」，
       统一收到状态列（StatusCell 里已有对应分支），勾选列回归纯勾选。 -->
</template>
