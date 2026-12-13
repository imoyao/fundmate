<template>
  <span class="dsc">
    <el-button type="primary" plain @click="open">建清仓持仓并挂回</el-button>

    <el-dialog
      v-model="visible"
      :title="`建清仓持仓 · ${subject}`"
      width="var(--dialog-width-form)"
      append-to-body
    >
      <template v-if="result">
        <p class="dsc__done">
          已建清仓持仓 #{{ result.position_id }}，挂回
          {{ result.txn_count }} 条流水（日志 #{{ result.log_id }}）
        </p>
        <p v-if="result.avg_price_unknown" class="dsc__note">
          买入腿缺份额，成本未知（后端不拿金额反推张数）；份额为 0
          是这批流水的事实结果。
        </p>
        <el-button
          v-if="!undone"
          type="danger"
          plain
          :loading="undoing"
          @click="undo"
        >
          撤销本次处理
        </el-button>
        <p v-else class="dsc__done">本次处理已撤销</p>
      </template>
      <template v-else>
        <p class="dsc__intro">
          这组流水净额 ≤ 0，按流水重建不出有效持仓。补建一条「已清仓」持仓 （0
          份额）把整组承接住，交易记录就留在账本里——删除是唯一会丢记录的路，
          不是唯一的路。
        </p>
        <p v-if="loading" class="dsc__note">正在核对这组流水…</p>
        <template v-else-if="preview">
          <p v-if="!preview.settleable" class="dsc__blocked">
            {{ preview.block_reason || "这组流水不能建清仓持仓" }}
          </p>
          <ul v-else class="dsc__facts">
            <li>
              标的：{{ preview.symbol }}
              <template v-if="preview.name">（{{ preview.name }}）</template>
            </li>
            <li>清仓日：{{ preview.cleared_at }}（组内最后一条流水归属日）</li>
            <li>
              挂回 {{ preview.attach_count }} 条：组内
              {{ preview.txn_count }} 条 + 同标的零份额流水
              {{ preview.sibling_count }} 条
              <template v-if="preview.sibling_count > 0">
                （后者在清单里看不见，成本金额就在它们身上）
              </template>
            </li>
            <li v-if="preview.avg_price_unknown">
              成本：未知（买入腿缺份额，不反推）
            </li>
            <li v-else>成本：{{ preview.avg_price.toFixed(4) }} 元/份</li>
          </ul>
        </template>
      </template>
      <template #footer>
        <el-button @click="visible = false">{{
          result ? "关闭" : "取消"
        }}</el-button>
        <el-button
          v-if="!result"
          type="primary"
          :disabled="!preview?.settleable"
          :loading="submitting"
          @click="submit"
        >
          确认建清仓持仓并挂回
        </el-button>
      </template>
    </el-dialog>
  </span>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import { ElMessage } from "element-plus";
import {
  previewSettleCleared,
  settleClearedUnowned,
  undoSettleCleared,
  type DanglingRefGroup,
  type SettleClearedPreview,
  type SettleClearedResult
} from "@/api/reconciliation";
import { reconGroupTitle } from "../utils/reconDisplay";

/**
 * 无归属组的第 5 个出口：净额 ≤ 0 时补建「已清仓」持仓并挂回。
 *
 * 为什么单独一个组件：`ReconItemAction.vue` 贴着 400 行门禁（只减不增），而这段
 * 「预演 → 二次确认 → 写入 → 可撤销」的编排与删除弹窗不是同一种交互（删除要打
 * 「删除」二字，这里要看清承接条数与成本未知），塞进去只会让两个流程互相牵连。
 */
const props = defineProps<{ group: DanglingRefGroup }>();
const emit = defineEmits<{ settled: [] }>();

const visible = ref(false);
const loading = ref(false);
const submitting = ref(false);
const undoing = ref(false);
const undone = ref(false);
const preview = ref<SettleClearedPreview | null>(null);
const result = ref<SettleClearedResult | null>(null);

const subject = computed(() =>
  reconGroupTitle(props.group.symbol, props.group.display_name)
);
const transactionIds = computed(() => props.group.transactions.map(t => t.id));

async function open(): Promise<void> {
  visible.value = true;
  result.value = null;
  undone.value = false;
  preview.value = null;
  loading.value = true;
  try {
    const res = await previewSettleCleared(transactionIds.value);
    preview.value = res.data;
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : "核对失败，请重试");
    visible.value = false;
  } finally {
    loading.value = false;
  }
}

async function submit(): Promise<void> {
  submitting.value = true;
  try {
    const res = await settleClearedUnowned({
      transaction_ids: transactionIds.value
    });
    result.value = res.data;
    emit("settled");
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : "建清仓持仓失败，请重试");
  } finally {
    submitting.value = false;
  }
}

async function undo(): Promise<void> {
  if (!result.value) return;
  undoing.value = true;
  try {
    await undoSettleCleared(result.value.log_id);
    undone.value = true;
    emit("settled");
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : "撤销失败，请重试");
  } finally {
    undoing.value = false;
  }
}
</script>

<style scoped>
.dsc {
  display: inline-flex;
}

.dsc__intro {
  margin: 0 0 8px;
  font-size: var(--text-body);
  line-height: 1.6;
  color: var(--text-primary);
}

.dsc__facts {
  padding-left: 18px;
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.8;
  color: var(--text-secondary);
}

.dsc__note {
  margin: 6px 0 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

.dsc__blocked {
  margin: 6px 0 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--color-warning-ink);
}

.dsc__done {
  margin: 0 0 10px;
  font-weight: 600;
  color: var(--color-success-ink);
}
</style>
