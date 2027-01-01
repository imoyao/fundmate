<template>
  <el-form
    ref="formRef"
    :model="form"
    :rules="rules"
    label-width="90px"
    size="large"
    class="flex flex-col gap-5"
  >
    <el-form-item label="选择可转债" prop="positionId">
      <el-select
        v-if="bondPositions.length > 0"
        v-model="form.positionId"
        class="w-full"
        filterable
        placeholder="选择要转股的可转债持仓"
        @change="onPositionSelect"
      >
        <el-option
          v-for="pos in bondPositions"
          :key="pos.id"
          :value="pos.id"
          :label="pos.name || pos.symbol"
        >
          <div class="flex justify-between items-center w-full">
            <span class="truncate" :style="{ color: 'var(--text-primary)' }">{{
              pos.name || pos.symbol
            }}</span>
            <span
              class="text-xs whitespace-nowrap"
              :style="{ color: 'var(--text-tertiary-ink)' }"
            >
              持有 {{ formatBondQty(pos.quantity) }} 张
            </span>
          </div>
        </el-option>
      </el-select>
      <div
        v-else
        class="text-xs"
        :style="{ color: 'var(--text-tertiary-ink)' }"
      >
        当前账户无债券持仓，无法登记转股。
      </div>
    </el-form-item>

    <template v-if="form.positionId && selectedPosition">
      <el-form-item label="转股张数" prop="quantity">
        <div class="w-full">
          <el-input-number
            v-model="form.quantity"
            style="width: 100%"
            :controls="false"
            :precision="0"
            :min="1"
            :max="heldQty"
            placeholder="输入转股张数"
          >
            <template #suffix>张</template>
          </el-input-number>
          <div
            class="text-xs mt-1"
            :style="{ color: 'var(--text-tertiary-ink)' }"
          >
            当前持有 {{ heldQty }} 张 ·
            <el-button link size="small" @click="form.quantity = heldQty"
              >全部转股</el-button
            >
          </div>
        </div>
      </el-form-item>

      <el-form-item label="正股代码" prop="targetSymbol">
        <el-input
          v-model="form.targetSymbol"
          placeholder="如 SH603327（条款命中会自动带出）"
          clearable
        />
      </el-form-item>

      <el-form-item label="转股价" prop="convertPrice">
        <div class="w-full">
          <el-input-number
            v-model="form.convertPrice"
            style="width: 100%"
            :controls="false"
            :precision="convertPriceMeta.precision"
            :step="convertPriceMeta.step"
            :min="0"
            placeholder="元/股"
          />
          <div
            class="text-xs mt-1"
            :style="{ color: 'var(--text-tertiary-ink)' }"
          >
            条款命中自动带出；未命中可手填，用于推算应得股数
          </div>
        </div>
      </el-form-item>

      <el-form-item label="应得股数">
        <div class="w-full">
          <el-input :model-value="derivedShares" readonly disabled />
          <div
            class="text-xs mt-1"
            :style="{ color: 'var(--text-tertiary-ink)' }"
          >
            向下取整（不足 1 股的零头自动作为碎股现金）；碎股现金约
            {{ formatPrice(fractionalCash, "bond") }} 元
          </div>
        </div>
      </el-form-item>

      <el-form-item label="交易日期" prop="trade_date">
        <el-date-picker
          v-model="form.trade_date"
          type="date"
          style="width: 100%"
          value-format="YYYY-MM-DD"
          :clearable="false"
          :disabled-date="disabledDate"
        />
      </el-form-item>

      <el-form-item label="备注">
        <el-input
          v-model="form.notes"
          type="textarea"
          :rows="2"
          placeholder="如「可转债转股，转股价 8.17」"
          style="width: 100%"
        />
      </el-form-item>

      <div class="flex justify-end">
        <el-button type="primary" :loading="submitting" @click="handleSubmit">
          确认转股
        </el-button>
      </div>
    </template>
  </el-form>
</template>

<script setup lang="ts">
import { ref, reactive, computed, onMounted } from "vue";
import { ElMessage } from "element-plus";
import type { FormInstance, FormRules } from "element-plus";
import {
  getPositionsGroupedByAccount,
  submitBondConvert
} from "@/api/positions";
import { getBondProfile } from "@/api/products/bond";
import { disabledTradeDate } from "@/utils/date";
import { formatPrice, priceInputMeta } from "@/utils/pricePrecision";
import type { Position } from "@/api/types";

/**
 * 手动可转债转股（M29/P2）：选债持仓 → 张数 / 正股 / 转股价 → 债腿转出 + 股腿转入，
 * 后端按账面价值结转。金额/股数/碎股现金口径由服务端计算，本组件只做预填与展示。
 */

const props = defineProps<{
  defaultLedgerId?: number | null;
  ledgers: { id: number; name: string }[];
}>();

const emit = defineEmits<{
  (e: "submit-success"): void;
}>();

const defaultForm = () => ({
  positionId: null as number | null,
  quantity: undefined as number | undefined,
  targetSymbol: "",
  convertPrice: undefined as number | undefined,
  trade_date: new Date().toISOString().slice(0, 10),
  notes: "可转债转股"
});

const formRef = ref<FormInstance>();
const form = reactive(defaultForm());
const positionsByAccount = ref<Record<string, Position[]>>({});
const selectedPosition = ref<Position | null>(null);
const submitting = ref(false);
const convertPriceMeta = priceInputMeta("bond");
const disabledDate = disabledTradeDate;

const currentLedger = computed(
  () => props.ledgers.find(l => l.id === props.defaultLedgerId) ?? null
);

const bondPositions = computed<Position[]>(() => {
  if (!currentLedger.value) return [];
  const list = positionsByAccount.value[String(currentLedger.value.id)] || [];
  return list.filter(p => p.type === "bond" && Number(p.quantity) > 0);
});

const heldQty = computed(() =>
  selectedPosition.value
    ? Math.round(Number(selectedPosition.value.quantity))
    : 0
);

const derivedShares = computed(() => {
  const qty = Number(form.quantity || 0);
  const price = Number(form.convertPrice || 0);
  if (qty <= 0 || price <= 0) return 0;
  return Math.floor((qty * 100) / price + 1e-9);
});

const fractionalCash = computed(() => {
  const qty = Number(form.quantity || 0);
  const price = Number(form.convertPrice || 0);
  const shares = derivedShares.value;
  return Math.max(0, qty * 100 - shares * price);
});

const rules = computed<FormRules>(() => ({
  positionId: [
    { required: true, message: "请选择可转债持仓", trigger: "change" }
  ],
  quantity: [
    { required: true, message: "请输入转股张数", trigger: "blur" },
    {
      validator: (
        _rule: unknown,
        value: number | undefined,
        cb: (e?: Error) => void
      ) => {
        if (!value || value <= 0) return cb(new Error("转股张数必须大于 0"));
        if (value > heldQty.value)
          return cb(new Error(`转股张数不能超过持有 ${heldQty.value} 张`));
        cb();
      },
      trigger: "blur"
    }
  ],
  targetSymbol: [
    { required: true, message: "请输入正股代码", trigger: "blur" }
  ],
  convertPrice: [
    { required: true, message: "请输入转股价", trigger: "blur" },
    {
      validator: (
        _rule: unknown,
        value: number | undefined,
        cb: (e?: Error) => void
      ) => {
        if (!value || value <= 0) return cb(new Error("转股价必须大于 0"));
        cb();
      },
      trigger: "blur"
    }
  ],
  trade_date: [{ required: true, message: "请选择日期", trigger: "change" }]
}));

const isDirty = computed(
  () =>
    form.positionId !== null ||
    Boolean(form.quantity) ||
    Boolean(form.targetSymbol) ||
    Boolean(form.convertPrice)
);

function formatBondQty(qty: number | string): string {
  return String(Math.round(Number(qty)));
}

async function fetchPositionsByAccount() {
  try {
    const res = await getPositionsGroupedByAccount();
    positionsByAccount.value = res?.data ?? {};
  } catch {
    positionsByAccount.value = {};
  }
}

async function fillFromTerms(symbol: string) {
  try {
    const res = await getBondProfile(symbol);
    const profile = res?.data;
    if (!profile) return;
    if (profile.stock_symbol) form.targetSymbol = profile.stock_symbol;
    if (profile.convert_price) form.convertPrice = profile.convert_price;
  } catch {
    // 条款未收录（404）时不阻断：用户可手填正股代码与转股价
  }
}

async function onPositionSelect(positionId: number) {
  const pos = bondPositions.value.find(p => p.id === positionId) ?? null;
  selectedPosition.value = pos;
  form.quantity = pos ? Math.round(Number(pos.quantity)) : undefined;
  form.targetSymbol = "";
  form.convertPrice = undefined;
  if (pos?.symbol) await fillFromTerms(pos.symbol);
}

async function handleSubmit() {
  const valid = await formRef.value?.validate().catch(() => false);
  if (!valid) return;
  if (!selectedPosition.value) {
    ElMessage.error("请先选择可转债持仓");
    return;
  }
  submitting.value = true;
  try {
    const res = await submitBondConvert({
      position_id: selectedPosition.value.id,
      quantity: form.quantity || 0,
      trade_date: form.trade_date,
      confirm_date: form.trade_date,
      target_symbol: form.targetSymbol || undefined,
      convert_price: form.convertPrice || undefined
    });
    if (res?.message === "ok") {
      ElMessage.success("转股已记账");
      emit("submit-success");
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : "转股提交失败");
  } finally {
    submitting.value = false;
  }
}

function resetForm() {
  Object.assign(form, defaultForm());
  selectedPosition.value = null;
}

onMounted(fetchPositionsByAccount);

defineExpose({ isDirty, resetForm });
</script>
