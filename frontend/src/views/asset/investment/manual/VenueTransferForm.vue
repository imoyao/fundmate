<template>
  <el-form
    ref="formRef"
    :model="form"
    label-width="90px"
    size="large"
    class="flex flex-col gap-5"
  >
    <!-- 持仓选择 -->
    <el-form-item label="选择持仓">
      <el-select
        v-model="form.positionId"
        filterable
        placeholder="选择要转托管的持仓（基金 / LOF / ETF）"
        :loading="loadingPositions"
        class="w-full"
        @change="onPositionChange"
      >
        <el-option
          v-for="p in transferablePositions"
          :key="p.id"
          :value="p.id"
          :label="`${p.symbol} ${p.name ?? ''}`"
        >
          <div class="flex items-center justify-between gap-4">
            <span>{{ p.symbol }} {{ p.name ?? "" }}</span>
            <span class="text-xs opt-meta">{{ p.quantity }} 份</span>
          </div>
        </el-option>
      </el-select>
      <!-- 预填落空必须说话：待办里那只是持仓派生出来的，若它已清仓 / 不在本账户，
           下拉里就没有这一项。静默留空时用户只会看到「点了没反应」。 -->
      <div v-if="prefillMissed" class="prefill-miss text-xs">
        <p>
          待办里这只持仓已不在可选列表（已清仓或不在本账户），不能直接转托管。
        </p>
        <p>
          补记历史买入去「买入」按场外申购记一笔；卖单挂错场所去对账中心改挂。
        </p>
        <div class="flex gap-2 mt-2">
          <el-button size="small" @click="emit('go-buy')">
            去补记场外买入
          </el-button>
          <el-button size="small" @click="emit('go-reconcile')">
            去对账中心改挂
          </el-button>
        </div>
      </div>
    </el-form-item>

    <!-- 迁移方向（由持仓场所派生，只读） -->
    <el-form-item v-if="selectedPosition" label="迁移方向">
      <div class="direction-line">
        <span
          >{{ venueLabel(fromVenue) }}（{{ selectedPosition.symbol }}）</span
        >
        <IconifyIconOffline icon="ep:arrow-right" class="mx-2" />
        <span> {{ venueLabel(toVenue) }}（{{ toSymbol }}） </span>
      </div>
    </el-form-item>

    <!-- 迁移份额 -->
    <el-form-item label="迁移份额">
      <div class="flex items-center gap-3 w-full">
        <el-input-number
          v-if="!transferAll"
          v-model="form.quantity"
          :min="0.0001"
          :max="maxQuantity"
          :precision="4"
          class="flex-1"
          placeholder="要迁移的份额"
        />
        <span v-else class="flex-1 all-quantity"
          >{{ maxQuantity }} 份（全部）</span
        >
        <el-checkbox v-model="transferAll">全部迁移</el-checkbox>
      </div>
    </el-form-item>

    <!-- 到账日与转托管费 -->
    <el-form-item label="到账日">
      <el-date-picker
        v-model="form.trade_date"
        type="date"
        value-format="YYYY-MM-DD"
        :clearable="false"
        :disabled-date="disabledTradeDate"
        style="width: 100%"
      />
    </el-form-item>
    <el-form-item label="转托管费">
      <el-input-number
        v-model="form.fee"
        :min="0"
        :precision="2"
        class="w-full"
        placeholder="券商实收费用，默认 0"
      />
    </el-form-item>

    <!-- 备注 -->
    <el-form-item label="备注">
      <el-input
        v-model="form.notes"
        type="textarea"
        :rows="2"
        placeholder="选填"
      />
    </el-form-item>

    <!-- 口径说明 -->
    <div class="transfer-hint text-xs">
      转托管只迁移份额、不动钱：成本跟着份额走，账户记两条流水（转出 + 转入，
      同组零现金流），不影响净投入与收益统计。到账日在券商受理后通常 T+2。
    </div>

    <!-- 提交（本表单自带提交：不走页面全局「确认记账」，同转换） -->
    <el-button
      type="primary"
      :loading="submitting"
      :disabled="!inputValid"
      @click="handleSubmit"
    >
      确认转托管
    </el-button>
  </el-form>
</template>

<script setup lang="ts">
import { ref, reactive, computed, watch } from "vue";
import type { FormInstance } from "element-plus";
import { ElMessage } from "element-plus";
import { IconifyIconOffline } from "@/components/ReIcon";
import { disabledTradeDate } from "@/utils/date";
import { genIdempotencyKey } from "@/utils/idempotency";
import { useFormDirtySnapshot } from "@/composables/useFormDirtySnapshot";
import {
  getPositionsGroupedByAccount,
  submitVenueTransfer
} from "@/api/positions";
import type { Position } from "@/api/types";
import { EXCHANGE_PREFIX_RE } from "./manualView/manualEntryModel";
import { getVenueLabel } from "@/constants/market";

defineOptions({ name: "VenueTransferForm" });

const props = defineProps<{
  defaultLedgerId?: number | null;
  /** 从「套利待办」卡进来时预填的持仓 id（份额/场所/成本仍由后端按持仓算） */
  prefillPositionId?: number | null;
}>();
const emit = defineEmits<{
  (e: "submit-success"): void;
  (e: "go-buy"): void;
  (e: "go-reconcile"): void;
}>();

const formRef = ref<FormInstance>();
const submitting = ref(false);
const loadingPositions = ref(false);
const positions = ref<Position[]>([]);

const form = reactive({
  positionId: null as number | null,
  quantity: undefined as number | undefined,
  fee: 0 as number | undefined,
  trade_date: new Date().toISOString().slice(0, 10),
  notes: ""
});
const transferAll = ref(true);

const { markFormClean, isDirty } = useFormDirtySnapshot(() => form);

/** 可迁移的持仓：基金 / LOF / ETF 且有份额（同一本账，方向由场所派生） */
const transferablePositions = computed(() =>
  positions.value.filter(
    p => ["fund", "etf"].includes(p.type) && p.quantity > 0
  )
);

const selectedPosition = computed(
  () => transferablePositions.value.find(p => p.id === form.positionId) ?? null
);

const maxQuantity = computed(() => selectedPosition.value?.quantity ?? 0);

/** 场所派生：库内 symbol 带交易所前缀 = 场内，裸码 = 场外（core/venues 同口径） */
const fromVenue = computed(() =>
  selectedPosition.value &&
  EXCHANGE_PREFIX_RE.test(selectedPosition.value.symbol)
    ? "EXCHANGE"
    : "OTC"
);
const toVenue = computed(() =>
  fromVenue.value === "EXCHANGE" ? "OTC" : "EXCHANGE"
);
const toSymbol = computed(() => {
  const s = selectedPosition.value?.symbol ?? "";
  return toVenue.value === "OTC" ? s.replace(EXCHANGE_PREFIX_RE, "") : s;
});

function venueLabel(venue: string): string {
  return getVenueLabel(venue);
}

const inputValid = computed(() => {
  if (!selectedPosition.value) return false;
  if (transferAll.value) return true;
  return (
    form.quantity !== undefined &&
    form.quantity > 0 &&
    form.quantity <= maxQuantity.value + 1e-9
  );
});

async function loadPositions() {
  if (!props.defaultLedgerId) return;
  loadingPositions.value = true;
  try {
    const res = await getPositionsGroupedByAccount();
    const rows = res.data?.[String(props.defaultLedgerId)] ?? [];
    positions.value = rows;
  } finally {
    loadingPositions.value = false;
  }
}

function onPositionChange() {
  transferAll.value = true;
  form.quantity = undefined;
}

/**
 * 待办卡预填（设计 §3.2）：只交出 `position_id`，**不重算**份额 / 场所 / 成本——
 * 那些由 `venue_transfer_service` 按持仓读取，前端多算一份就会有两个口径。
 *
 * 持仓是异步拉的，故预填必须等列表到了再落；`pendingPrefill` 保证只应用一次，
 * 否则用户清空选择后、任何一次列表刷新都会把它重新选中。
 */
const pendingPrefill = ref<number | null>(null);

/** 预填 id 已交出、持仓列表也到了，却不在可选列表里 ⇒ 需要一句人话解释 */
const prefillMissed = computed(() => {
  const id = pendingPrefill.value;
  return Boolean(
    id &&
    !loadingPositions.value &&
    !form.positionId &&
    !transferablePositions.value.some(p => p.id === id)
  );
});

watch(
  () => props.prefillPositionId,
  id => {
    pendingPrefill.value = id ?? null;
  },
  { immediate: true }
);

watch(
  transferablePositions,
  () => {
    const id = pendingPrefill.value;
    if (!id || !transferablePositions.value.some(p => p.id === id)) return;
    form.positionId = id;
    transferAll.value = true;
    pendingPrefill.value = null;
  },
  { immediate: true }
);

async function handleSubmit() {
  const pos = selectedPosition.value;
  if (!pos || !inputValid.value) return;
  submitting.value = true;
  try {
    const res = await submitVenueTransfer(pos.id, {
      to_venue: toVenue.value as "OTC" | "EXCHANGE",
      quantity: transferAll.value ? null : (form.quantity ?? null),
      fee: form.fee || 0,
      trade_date: form.trade_date,
      ledger_id: props.defaultLedgerId ?? null,
      notes: form.notes || null,
      idempotency_key: genIdempotencyKey()
    });
    const d = res.data;
    ElMessage.success(
      `转托管已记录：${d?.from_symbol} → ${d?.to_symbol}，${d?.quantity} 份（组 ${d?.group_no ?? ""}）`
    );
    emit("submit-success");
  } catch (err) {
    // http 层已弹错误提示（错误信封），这里只留控制台便于排查
    console.warn("转托管提交失败", err);
  } finally {
    submitting.value = false;
  }
}

function resetForm() {
  form.positionId = null;
  form.quantity = undefined;
  form.fee = 0;
  form.trade_date = new Date().toISOString().slice(0, 10);
  form.notes = "";
  transferAll.value = true;
  // 重置后重拉一次持仓：刚转完的份额数量已变（OTC 行清零 / 场内行新增）
  void loadPositions();
  markFormClean();
}

defineExpose({ handleSubmit, resetForm, isDirty });

void loadPositions();
</script>

<style scoped>
.direction-line {
  display: flex;
  align-items: center;
  font-size: var(--text-body);
  color: var(--text-primary);
}

.opt-meta,
.all-quantity {
  color: var(--text-tertiary-ink);
}

.prefill-miss {
  margin-top: 4px;
  color: var(--color-warning, var(--text-secondary));
}

.transfer-hint {
  padding: 6px 10px;
  color: var(--text-tertiary-ink);
  background: color-mix(in srgb, var(--brand-100) 55%, transparent);
  border-radius: var(--radius-sm);
}
</style>
