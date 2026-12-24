<template>
  <!--
    抽屉第 ② 段「投资轨迹」。
    owner 原话：「首先要看到这个产品的投资轨迹，或者买卖记录，这样才知道缺了哪些内容」；
    后续补充：记错的流水要在**这一段**直接改（编辑 / 删除），而不是去新增一条。
    数据源走已统一的 TransactionTable（#2104，产品详情 / 账本 Tab / 持仓抽屉共用），
    容器各自取数：有账本按账本 + 代码查，没账本按代码查，并明确显示「未归账本」。
  -->
  <section class="recon-trail">
    <div class="recon-trail__head">
      <div>
        <h3 class="recon-trail__title">这个产品的投资轨迹</h3>
        <p class="recon-trail__hint">
          账本：{{ ledgerName }} · 共 {{ total }} 笔，已显示
          {{ rows.length }} 笔
        </p>
      </div>
      <div class="recon-trail__actions">
        <el-button
          v-if="canAddBuy"
          size="small"
          type="primary"
          plain
          @click="goManualBuy"
        >
          补记买入流水
        </el-button>
        <el-button size="small" text @click="load">刷新流水</el-button>
      </div>
    </div>

    <div v-if="loading" class="recon-trail__loading" role="status">
      正在读取交易流水…
    </div>

    <SoftBanner v-else-if="error" variant="warning" icon="ep:warning">
      {{ error }}
      <template #actions>
        <el-button size="small" @click="load">重新加载</el-button>
      </template>
    </SoftBanner>

    <template v-else-if="rows.length">
      <TransactionTable
        :rows="rows"
        mode="compact"
        show-account
        show-fee
        show-edit
        show-delete
        :edit-disabled-reason="editDisabledReason"
        table-id="recon-investment-trail"
        :max-height="260"
        @edit="openEdit"
        @delete="onDelete"
      />
      <p class="recon-trail__tip">{{ tipText }}</p>
      <div v-if="hasMore" class="recon-trail__more">
        <el-button size="small" text :loading="loadingMore" @click="loadMore">
          加载更多（还有 {{ total - rows.length }} 笔）
        </el-button>
      </div>
    </template>

    <div v-else class="recon-trail__empty">
      <p>{{ emptyHint }}</p>
      <el-button size="small" @click="goImport">前往交易导入</el-button>
    </div>

    <!-- 行内编辑弹窗：复用账本抽屉的唯一实现，禁止另写一份编辑表单 -->
    <TransactionEditDialog
      v-model="editVisible"
      :transaction="editingTxn"
      :asset-type="editingAssetType"
      :symbol="symbol ?? undefined"
      @saved="handleSaved"
    />
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { ElMessage, ElMessageBox } from "element-plus";
import SoftBanner from "@/components/SoftBanner/index.vue";
import TransactionTable from "@/components/TransactionTable/index.vue";
import {
  isTransferRow,
  type TransactionRow
} from "@/components/TransactionTable/model";
import { getLedgerTransactions } from "@/api/ledger";
import { getTransactions } from "@/api/transactions";
import { deleteTransaction } from "@/api/transaction";
import { errorMessageOf } from "@/utils/errorMessage";
import { transactionDeleteConfirmText } from "@/utils/transactionDeleteConfirm";
import {
  reloadAfterDividendEdit,
  type TxnRecordLike
} from "@/views/asset/ledgers/components/transactionEdit/transactionEditModel";
import TransactionEditDialog from "@/views/asset/ledgers/components/TransactionEditDialog.vue";
import {
  buildErrorPrefill,
  saveErrorPrefill
} from "@/views/asset/investment/mcp-import/components/errorPrefill";
import { useReconLedger } from "../composables/useReconLedger";
import { trailEditBlockReason } from "../utils/reconDrawer";

defineOptions({ name: "ReconInvestmentTrail" });

const props = defineProps<{
  symbol: string | null;
  ledgerId: number | null;
  /** 产品名（删除确认文案里点明是哪只，避免删错）；头部已展示，代码兜底 */
  productName?: string | null;
  /** 持仓资产类型：带出正确表单口径后预填「补记买入流水」 */
  assetType?: string | null;
}>();

/** 改完 / 删完通知外层：持仓已按剩余流水重算，差异卡与队列卡都过期了 */
const emit = defineEmits<{ changed: [] }>();

const router = useRouter();
const { ensure, nameOf } = useReconLedger();
const PAGE_SIZE = 50;
const rows = ref<TransactionRow[]>([]);
const total = ref(0);
const loading = ref(false);
const loadingMore = ref(false);
const error = ref("");
/** 后端 total 已全部取回时不再显示「加载更多」；避免点一下发一个空请求 */
const hasMore = computed(() => rows.value.length < total.value);

const ledgerName = computed(() => nameOf(props.ledgerId));
/** 真正没归属的行：底部说明据此分叉，不再对整屏无条件承诺「可以直接编辑」 */
const unassignedCount = computed(
  () => rows.value.filter(r => r.ledger_id == null).length
);
/** 说明文案收在 script：模板里长中文与插值同行会被 prettier 拆成多段，读起来断句 */
const tipText = computed(() =>
  unassignedCount.value
    ? `其中 ${unassignedCount.value} 笔还没归属账本，先在账户管理页「未归置数据」归入后才能编辑；其余可直接编辑或删除。`
    : "流水记错了可以直接编辑或删除。"
);
const emptyHint = computed(() =>
  props.ledgerId === null
    ? "这个产品还没有归属账本，账本详情页里也查不到它。先归置账本，或从交易导入补上流水。"
    : "这个账本里还没有该产品的交易流水。缺的很可能就是这一笔，先去交易导入补上。"
);

/** 后端行字段名是 txn_type，公共表格统一收 type（#2104 的唯一分歧） */
function toRows(raw: unknown[]): TransactionRow[] {
  return raw.map((r, index) => {
    const row = (r ?? {}) as Record<string, unknown>;
    return {
      ...row,
      id: Number(row.id ?? index + 1),
      type: String(row.txn_type ?? row.type ?? "other")
    } as TransactionRow;
  });
}

/** 两种信封都兼容：{data:[...],total} / {data:{items:[...],total}}，取不到就当空态 */
function extract(raw: unknown): { list: unknown[]; count: number } {
  const payload = (raw as Record<string, unknown>) ?? {};
  const data = (payload.data ?? payload) as unknown;
  if (Array.isArray(data)) {
    return { list: data, count: Number(payload.total ?? data.length) };
  }
  const wrapped = (data ?? {}) as Record<string, unknown>;
  const list = wrapped.items ?? wrapped.list ?? wrapped.rows;
  return {
    list: Array.isArray(list) ? list : [],
    count: Number(wrapped.total ?? payload.total ?? 0)
  };
}

/** 按页码取一页：有账本走账本接口，没账本走全局接口。两种信封 total 位置不同，extract 统一收口。 */
async function fetchPage(
  page: number
): Promise<{ list: unknown[]; count: number }> {
  const raw = props.ledgerId
    ? await getLedgerTransactions(props.ledgerId, {
        page,
        per_page: PAGE_SIZE,
        search: props.symbol ?? undefined
      })
    : await getTransactions({
        symbol: props.symbol ?? undefined,
        page,
        per_page: PAGE_SIZE
      });
  return extract(raw);
}

/** 首次加载 / 切换标的：重置到第 1 页，替换全部行 */
async function load(): Promise<void> {
  if (!props.symbol) {
    rows.value = [];
    total.value = 0;
    return;
  }
  loading.value = true;
  error.value = "";
  try {
    const { list, count } = await fetchPage(1);
    rows.value = toRows(list);
    total.value = count;
  } catch {
    // 流水取不到不该拖垮整个抽屉：给一句人话 + 重试，下面的处理动作照常可用
    rows.value = [];
    total.value = 0;
    error.value = "交易流水暂时没加载出来，可以重试，也可以去账本详情页对照。";
  } finally {
    loading.value = false;
  }
}

/** 加载更多：追加下一页，不丢已显示的行；并发/已取尽时直接返回 */
async function loadMore(): Promise<void> {
  if (loadingMore.value || !hasMore.value) return;
  loadingMore.value = true;
  try {
    const nextPage = Math.floor(rows.value.length / PAGE_SIZE) + 1;
    const { list, count } = await fetchPage(nextPage);
    rows.value = [...rows.value, ...toRows(list)];
    total.value = count;
  } catch {
    error.value = "更多流水没加载出来，可以再点一次。";
  } finally {
    loadingMore.value = false;
  }
}

function goImport(): void {
  void router.push("/inventory/investment/import");
}

/** 购买产物有资产类型即可直达带账户/产品预填的手动记账页（#3961） */
const canAddBuy = computed(() => Boolean(props.symbol && props.assetType));

function goManualBuy(): void {
  if (!props.symbol) return;
  saveErrorPrefill(
    buildErrorPrefill({
      source: "reconcile",
      opName: "买入",
      ledgerId: props.ledgerId,
      symbol: props.symbol,
      name: props.productName ?? "",
      assetType: props.assetType ?? undefined,
      tradeDate: "",
      error: ""
    }),
    window.sessionStorage
  );
  void router.push("/investment/manual");
}

/* ── 行内编辑 / 删除 ──────────────────────────────────────────────
 * 编辑弹窗复用 TransactionEditDialog（唯一实现）；删除确认文案走
 * utils/transactionDeleteConfirm（与持仓抽屉共用，不许再写第二份）。 */

const editVisible = ref(false);
const editingTxn = ref<TxnRecordLike | null>(null);
const editingAssetType = computed(
  () => editingTxn.value?.asset_type ?? undefined
);

/** 未归属账本的行编辑置灰（后端 PATCH 只接受已归账本的流水）；删除照常可用 */
function editDisabledReason(row: TransactionRow): string {
  return trailEditBlockReason(row);
}

function openEdit(row: unknown): void {
  editingTxn.value = row as TxnRecordLike;
  editVisible.value = true;
}

function handleSaved(data: TxnRecordLike): void {
  const updated = (data ?? {}) as Partial<TransactionRow>;
  if (reloadAfterDividendEdit(updated, load, () => emit("changed"))) return;
  const idx = rows.value.findIndex(t => t.id === updated.id);
  if (idx !== -1) {
    Object.assign(rows.value[idx], updated);
  }
  emit("changed"); // 数量 / 价格同样会改份额与成本：抽屉上方数字与队列卡过期
}
/** 删除单笔流水：确认文案与控制流沿用持仓抽屉口径（后端按剩余流水重算持仓） */
async function onDelete(row: unknown): Promise<void> {
  const txn = row as TransactionRow;
  if (txn.id == null) return;

  const label = props.productName || props.symbol || "该产品";
  const isTransfer = isTransferRow(txn) || Boolean(txn.transfer_group);
  try {
    await ElMessageBox.confirm(
      transactionDeleteConfirmText(label, { isTransfer }),
      isTransfer ? "删除整组转托管？" : "删除这笔交易？",
      { confirmButtonText: "删除", cancelButtonText: "取消", type: "warning" }
    );
  } catch {
    return; // 用户取消
  }

  try {
    const res = await deleteTransaction(txn.id);
    const deletedCount = res?.data?.deleted_count ?? 1;
    if (res?.data?.orphan_leg) {
      ElMessage.success("已清理转托管残留，持仓已重算");
    } else if (deletedCount > 1) {
      ElMessage.success(
        `已删除整组转托管（${deletedCount} 条），两端持仓已重算`
      );
    } else {
      ElMessage.success("交易已删除，持仓已重算");
    }
    await load();
    emit("changed");
  } catch (e) {
    ElMessage.error(errorMessageOf(e) || "删除失败");
  }
}

onMounted(() => {
  void ensure();
});

watch(
  () => [props.symbol, props.ledgerId],
  () => {
    void load();
  },
  { immediate: true }
);
</script>

<style scoped>
.recon-trail {
  padding: var(--space-standard);
  margin-bottom: var(--space-standard);
  background: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-lg);
}

.recon-trail__head {
  display: flex;
  gap: var(--space-2);
  align-items: flex-start;
  justify-content: space-between;
  margin-bottom: 10px;
}

.recon-trail__title {
  margin: 0;
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--text-primary);
}

.recon-trail__actions {
  display: flex;
  flex-shrink: 0;
  gap: var(--space-2);
  align-items: center;
}

.recon-trail__hint {
  margin: 4px 0 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.recon-trail__loading,
.recon-trail__empty {
  padding: var(--space-standard);
  font-size: var(--text-small);
  color: var(--text-secondary);
  text-align: center;
}

.recon-trail__empty p {
  margin: 0 0 10px;
  line-height: 1.7;
}

.recon-trail__tip {
  margin: 10px 0 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

.recon-trail__more {
  display: flex;
  justify-content: center;
  margin-top: var(--space-2);
}
</style>
