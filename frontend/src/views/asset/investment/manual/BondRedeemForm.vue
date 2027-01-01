<template>
  <el-form
    ref="formRef"
    :model="form"
    :rules="rules"
    label-width="90px"
    size="large"
    class="flex flex-col gap-5"
  >
    <!-- 选择持仓：兑付必须落到已有债券持仓，不能新建（与分红同一约束） -->
    <el-form-item label="选择债券" prop="positionId">
      <el-select
        v-if="bondPositions.length > 0"
        :key="positionSelectKey"
        v-model="form.positionId"
        class="w-full"
        filterable
        placeholder="选择要兑付的债券持仓"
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
        当前账户无债券持仓，无法登记兑付。
      </div>
    </el-form-item>

    <template v-if="form.positionId && selectedPosition">
      <!-- 兑付子类型：三种退出原因口径相同（到账净额+份额注销），落 extra.redeem_kind 区分 -->
      <el-form-item label="兑付类型" prop="redeemKind">
        <el-select v-model="form.redeemKind" class="w-full">
          <el-option label="到期兑付" value="maturity" />
          <el-option label="强赎兑付" value="force_redeem" />
          <el-option label="回售兑付" value="put" />
        </el-select>
      </el-form-item>

      <!-- 兑付数量：默认全部（到期兑付通常就是清仓），可改成部分兑付（回售 / 部分强赎） -->
      <el-form-item label="兑付数量" prop="quantity">
        <div class="w-full">
          <el-input-number
            v-model="form.quantity"
            style="width: 100%"
            :controls="false"
            :precision="0"
            :min="1"
            :max="heldQty"
            placeholder="输入兑付张数"
          >
            <template #suffix>张</template>
          </el-input-number>
          <div
            class="text-xs mt-1"
            :style="{ color: 'var(--text-tertiary-ink)' }"
          >
            当前持有 {{ heldQty }} 张 ·
            <el-button link size="small" @click="form.quantity = heldQty"
              >全部兑付</el-button
            >
          </div>
        </div>
      </el-form-item>

      <!-- 到账净额：这是兑付的**唯一**金额来源，不是「价格 × 数量」 -->
      <el-form-item label="到账净额" prop="netAmount">
        <div class="w-full">
          <el-input-number
            v-model="form.netAmount"
            style="width: 100%"
            :controls="false"
            :precision="2"
            :min="0"
            placeholder="输入交割单「发生金额」"
          >
            <template #suffix>元</template>
          </el-input-number>
          <div
            class="text-xs mt-1"
            :style="{ color: 'var(--text-tertiary-ink)' }"
          >
            填交割单的「发生金额」（清仓额 + 利息 −
            代扣税），已实现盈亏按它计算； 不要填「成交价格 ×
            张数」，否则利息与代扣税会记丢。
          </div>
        </div>
      </el-form-item>

      <!-- 折算单价：只读派生，用于和交割单逐行核对，不参与提交 -->
      <el-form-item label="折算单价">
        <div class="w-full">
          <el-input :model-value="impliedPrice" readonly disabled>
            <template #append>元/张</template>
          </el-input>
          <div
            class="text-xs mt-1"
            :style="{ color: 'var(--text-tertiary-ink)' }"
          >
            净额 ÷ 张数，仅用于核对；系统按它反算流水单价，不覆盖净额
          </div>
        </div>
      </el-form-item>

      <!-- 交易日期 -->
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
          placeholder="如「到期兑付，税前利息 60 / 代扣税 12」"
          style="width: 100%"
        />
      </el-form-item>
    </template>
  </el-form>
</template>

<script setup lang="ts">
import { ref, reactive, computed, onMounted } from "vue";
import { ElMessage } from "element-plus";
import type { FormInstance, FormRules } from "element-plus";
import { getPositionsGroupedByAccount } from "@/api/positions";
import { usePositionSubmit } from "@/composables/usePositionSubmit";
import { disabledTradeDate } from "@/utils/date";
import { formatPrice } from "@/utils/pricePrecision";
import type { Position } from "@/api/types";
import {
  buildBondRedeemPayload,
  impliedUnitPrice,
  type BondRedeemKind
} from "./bondRedeemPayload";

/**
 * 债券兑付（到期还本付息 / 强赎 / 回售）的手工入口。
 *
 * ## 为什么需要这个表单
 *
 * 交割单上这笔业务是**三行**：清仓（30 × 104）、利息（30 × 2）、代扣税（−12）。
 * 但账本只该记**两笔**：兑付 3120（含本金与补偿）+ 利息净额 48（税前 60 / 税 12）。
 * 此前没有兑付入口，用户只能拆成「卖出 + 现金分红 + 扣税」三笔硬凑，
 * 而 `sell` 必须过当日撮合区间校验（104 不在 105.878 ~ 105.915 内）⇒ 直接录不进去。
 *
 * ## 金额口径（与卖出路径的三处刻意不同，见 `position_bond_command` 文件头）
 *
 * 1. 金额是「到账净额」而不是「价格 × 数量」：付息 / 强赎溢价时两者本来不等；
 * 2. 已实现盈亏不再减 fee（`net_amount` 已经是扣费后净额）；
 * 3. 份额不足直接报错、不降级成孤儿。
 *
 * 故本表单**只收净额**，单价由系统反算（`resolve_redeem_intent` 的单价反算分支），
 * 用户填的「折算单价」是只读派生量，仅用于核对，不进请求体。
 *
 * 载荷组装与那三条不变量都在 `bondRedeemPayload.ts`（纯函数 + 单测钉住），
 * 本组件只负责校验、取值与交互。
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
  redeemKind: "maturity" as BondRedeemKind,
  quantity: undefined as number | undefined,
  netAmount: undefined as number | undefined,
  trade_date: new Date().toISOString().slice(0, 10),
  notes: "债券到期兑付"
});

const formRef = ref<FormInstance>();
const form = reactive(defaultForm());
const positionSelectKey = ref(0);
const positionsByAccount = ref<Record<string, Position[]>>({});
const selectedPosition = ref<Position | null>(null);

const disabledDate = disabledTradeDate;

const currentLedger = computed(
  () => props.ledgers.find(l => l.id === props.defaultLedgerId) ?? null
);

/** 只列本账户的**在持**债券：兑付是「把持仓清零」，没有持仓就无从兑付 */
const bondPositions = computed<Position[]>(() => {
  if (!currentLedger.value) return [];
  const list = positionsByAccount.value[String(currentLedger.value.id)] || [];
  return list.filter(p => p.type === "bond" && Number(p.quantity) > 0);
});

/** 持仓张数：API 已换算成「张」（后端 `Money.min_unit_to_shares`），取整避免浮点尾巴 */
const heldQty = computed(() =>
  selectedPosition.value
    ? Math.round(Number(selectedPosition.value.quantity))
    : 0
);

/** 折算单价（元/张）：只读派生，仅用于与交割单核对，不进请求体。
 *  位数走 `formatPrice(…, 'bond')`（可转债 3 位），不写死 toFixed（guard_price_precision）。 */
const impliedPrice = computed(() =>
  formatPrice(impliedUnitPrice(form.quantity, form.netAmount), "bond")
);

const rules = computed<FormRules>(() => ({
  positionId: [
    { required: true, message: "请选择债券持仓", trigger: "change" }
  ],
  quantity: [
    { required: true, message: "请输入兑付张数", trigger: "blur" },
    {
      validator: (
        _rule: unknown,
        value: number | undefined,
        cb: (e?: Error) => void
      ) => {
        if (!value || value <= 0) return cb(new Error("兑付张数必须大于 0"));
        if (value > heldQty.value)
          return cb(new Error(`兑付张数不能超过持有 ${heldQty.value} 张`));
        cb();
      },
      trigger: "blur"
    }
  ],
  netAmount: [
    { required: true, message: "请输入到账净额", trigger: "blur" },
    {
      validator: (
        _rule: unknown,
        value: number | undefined,
        cb: (e?: Error) => void
      ) => {
        if (value === undefined || value === null)
          return cb(new Error("请输入到账净额"));
        if (value <= 0) return cb(new Error("到账净额必须大于 0"));
        cb();
      },
      trigger: "blur"
    }
  ],
  trade_date: [{ required: true, message: "请选择日期", trigger: "change" }]
}));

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

function onPositionSelect(positionId: number) {
  const pos = bondPositions.value.find(p => p.id === positionId) ?? null;
  selectedPosition.value = pos;
  // 默认全部兑付：到期兑付绝大多数就是清仓，让用户少填一个数
  form.quantity = pos ? Math.round(Number(pos.quantity)) : undefined;
  form.netAmount = undefined;
}

/** 兑付载荷（提交与预览共用，口径只有一份：见 bondRedeemPayload） */
function buildPayload() {
  const pos = selectedPosition.value;
  if (!pos) return null;
  return buildBondRedeemPayload({
    position: pos,
    ledgerName: currentLedger.value?.name,
    ledgerId: props.defaultLedgerId,
    quantity: form.quantity || 0,
    netAmount: form.netAmount || 0,
    redeemKind: form.redeemKind,
    tradeDate: form.trade_date,
    notes: form.notes
  });
}

/** 预览用：张数或净额没填够时返回 null，不送半成品载荷去换 400 */
function buildPreviewPayload() {
  if (!selectedPosition.value || !form.quantity || !form.netAmount) return null;
  return buildPayload();
}

async function handleSubmit() {
  const valid = await formRef.value?.validate().catch(() => false);
  if (!valid) return;
  if (!selectedPosition.value) {
    ElMessage.error("请先选择债券持仓");
    return;
  }

  const body = buildPayload();
  if (!body) return;

  const { submitPosition } = usePositionSubmit();
  const ok = await submitPosition(body);
  if (ok) emit("submit-success");
}

// ── 未保存离开保护（#1891 同款）：脏状态住在表单内，父页只能间接读，故 expose 出去 ──
const initialSnapshot = ref("");
function markFormClean() {
  initialSnapshot.value = JSON.stringify(form);
}
const isDirty = computed(() => JSON.stringify(form) !== initialSnapshot.value);
markFormClean();

function resetForm() {
  Object.assign(form, defaultForm());
  selectedPosition.value = null;
  positionsByAccount.value = {};
  formRef.value?.resetFields();
  positionSelectKey.value++;
  markFormClean();
}

onMounted(fetchPositionsByAccount);

defineExpose({ handleSubmit, resetForm, isDirty, buildPreviewPayload });
</script>

<style scoped>
/* 输入基线高度令牌（40px），与 BuyForm / SellForm / DividendForm 一致 */
.el-form {
  --input-height: 40px;
}
</style>
