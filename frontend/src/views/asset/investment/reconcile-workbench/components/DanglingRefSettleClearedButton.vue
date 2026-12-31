<template>
  <span class="dsc">
    <el-tooltip
      content="这组交易已经了结（或早期买入没记份额），重建不出还在持有的持仓；补建一条 0 份额的已清仓持仓，把交易留在账本里，不删除任何交易。"
      placement="top"
    >
      <el-button type="primary" plain @click="open">补建已清仓持仓</el-button>
    </el-tooltip>

    <el-dialog
      v-model="visible"
      class="recon-dialog"
      :title="`补建已清仓持仓 · ${subject}`"
      width="var(--dialog-width-form)"
      append-to-body
    >
      <template v-if="result">
        <p class="dsc__done">
          已补建已清仓持仓：持仓记录 #{{ result.position_id }}，{{
            result.txn_count
          }}
          条交易已保留在账本里（未删除任何交易）
        </p>
        <ul class="dsc__facts">
          <li>所在账本：{{ reconLedgerName(result.ledger_name) }}</li>
          <li>产品：{{ reconGroupTitle(result.symbol, result.name, true) }}</li>
          <li>
            清仓日期：{{ formatDate(result.cleared_at) }}；持仓份额为
            0，流水已挂回这条持仓
          </li>
        </ul>
        <p v-if="result.avg_price_unknown" class="dsc__note">
          早期买入没记份额，成本暂时算不出（不会拿金额反推份数）；这条记录的份额记为
          0，与已清仓的持仓一致。
        </p>
        <p class="dsc__note">
          操作编号 #{{
            result.log_id
          }}；关闭弹窗后仍可在对账中心「已处理」里撤销
        </p>
        <div class="dsc__actions">
          <el-button v-if="ledgerRoute" type="primary" plain @click="goLedger">
            去该账本查看
          </el-button>
          <el-button
            v-if="!undone"
            type="danger"
            plain
            :loading="undoing"
            @click="undo"
          >
            撤销这次处理
          </el-button>
        </div>
        <p v-if="undone" class="dsc__done">本次处理已撤销</p>
        <p v-if="ledgerRoute" class="dsc__note">
          将打开该账本的交易记录，并按「{{
            reconGroupTitle(result.symbol, result.name)
          }}」筛选
        </p>
      </template>
      <template v-else>
        <p class="dsc__intro">
          这组交易已经了结，但账上一直没有对应的持仓记录。补建一条 0
          份额的「已清仓」
          持仓（不删除任何交易），把这组交易挂回账本——明细和成本凭证都会保留。
        </p>
        <p v-if="loading" class="dsc__note">正在核对这些交易…</p>
        <template v-else-if="preview">
          <p v-if="!preview.settleable" class="dsc__blocked">
            {{ preview.block_reason || "这组暂时不能补建已清仓持仓" }}
          </p>
          <ul v-else class="dsc__facts">
            <li>
              标的：{{ reconGroupTitle(preview.symbol, preview.name, true) }}
            </li>
            <li v-if="preview.ledger_name">
              所在账本：{{ reconLedgerName(preview.ledger_name) }}
            </li>
            <li>
              清仓日期：{{
                formatDate(preview.cleared_at)
              }}（取这组最后一条交易的日期）
            </li>
            <li>
              保留 {{ preview.attach_count }} 条交易：本组
              {{ preview.txn_count }} 条
              <template v-if="preview.sibling_count > 0">
                ，另外 {{ preview.sibling_count }}
                条同标的、没记份额的历史交易也会一起挂回（它们在清单里看不到，成本金额就在其中）
              </template>
            </li>
            <li v-if="preview.avg_price_unknown">
              成本：暂时算不出（早期买入没记份额）
            </li>
            <li v-else>成本价：{{ preview.avg_price.toFixed(4) }} 元/份</li>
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
          确认补建已清仓持仓
        </el-button>
      </template>
    </el-dialog>
  </span>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import { useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import {
  previewSettleCleared,
  settleClearedUnowned,
  undoSettleCleared,
  type DanglingRefGroup,
  type SettleClearedPreview,
  type SettleClearedResult
} from "@/api/reconciliation";
import { formatDate } from "@/utils/date";
import { reconGroupTitle, reconLedgerName } from "../utils/reconDisplay";
import { settleClearedLedgerRoute } from "../utils/settleClearedTrail";

/**
 * 无归属组的第 5 个出口：净额 ≤ 0 时补建「已清仓」记录并挂回。
 *
 * 为什么单独一个组件：`ReconItemAction.vue` 贴着 400 行门禁（只减不增），而这段
 * 「预演 → 二次确认 → 写入 → 可撤销」的编排与删除弹窗不是同一种交互（删除要打
 * 「删除」二字，这里要看清承接条数与成本未知），塞进去只会让两个流程互相牵连。
 * 对外文案统一说「已清仓 / 保留交易」，不把「建清仓持仓并挂回」这类内部说法丢给用户。
 */
const props = defineProps<{ group: DanglingRefGroup }>();
const emit = defineEmits<{ settled: [] }>();
const router = useRouter();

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
const ledgerRoute = computed(() =>
  result.value
    ? settleClearedLedgerRoute(result.value.ledger_id, result.value.symbol)
    : null
);

function goLedger(): void {
  if (!ledgerRoute.value) return;
  visible.value = false;
  void router.push(ledgerRoute.value);
}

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
    ElMessage.error(e instanceof Error ? e.message : "处理失败，请重试");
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

.dsc__actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin: 10px 0;
}
</style>
