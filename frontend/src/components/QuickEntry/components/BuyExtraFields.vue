<template>
  <!-- 配置目标 + 备注 + 定投计划关联（#980 拆自 BuyForm.vue）。
       两者都是「本笔交易的补充信息」，与价格/数量/金额/手续费那组核心字段不同层级，
       故独立成块；也是 BuyForm 回落 400 行门禁的那部分行数。状态仍住父层。 -->
  <el-form-item v-if="planPicker" label="定投计划">
    <el-select
      v-model="planIdModel"
      class="w-full"
      style="display: block; width: 100%"
      placeholder="不关联计划"
      clearable
      :loading="plansLoading"
    >
      <el-option
        v-for="plan in activePlans"
        :key="plan.id"
        :label="planLabel(plan)"
        :value="plan.id"
      />
    </el-select>
    <div
      v-if="!plansLoading && !activePlans.length"
      class="mt-1 text-xs"
      style="color: var(--text-tertiary-ink)"
    >
      还没有在投的定投计划，可先到「定投计划」页创建
    </div>
    <div
      v-else-if="planPicker && planIdModel"
      class="mt-1 text-xs"
      style="color: var(--text-tertiary-ink)"
    >
      本笔买入会计入该计划的执行情况
    </div>
  </el-form-item>

  <el-form-item label="配置目标" prop="allocation">
    <el-select
      v-model="allocationModel"
      class="w-full"
      style="display: block; width: 100%"
      placeholder="选择配置目标"
    >
      <el-option
        v-for="opt in ALLOCATION_OPTIONS"
        :key="opt.value"
        :label="opt.label"
        :value="opt.value"
      />
    </el-select>
  </el-form-item>

  <el-form-item :label="TRADE_FIELD_LABELS.notes">
    <el-input
      v-model="notesModel"
      type="textarea"
      :rows="2"
      placeholder="补充交易理由（选填）"
      style="width: 100%"
    />
  </el-form-item>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { ALLOCATION_OPTIONS, TRADE_FIELD_LABELS } from "@/constants";
import { listRecurringPlans } from "@/api/recurring";
import type { RecurringPlan } from "@/api/recurring";

const props = defineProps<{
  allocation: string;
  notes: string;
  /** 是否显示定投计划关联（仅「定投」录入通道开启） */
  planPicker?: boolean;
  planId?: number | null;
  symbol?: string;
}>();
const emit = defineEmits<{
  "update:allocation": [value: string];
  "update:notes": [value: string];
  "update:planId": [value: number | null];
}>();

const allocationModel = computed({
  get: () => props.allocation,
  set: val => emit("update:allocation", val)
});
const notesModel = computed({
  get: () => props.notes,
  set: val => emit("update:notes", val)
});
const planIdModel = computed({
  get: () => props.planId ?? null,
  set: (val: number | null) => emit("update:planId", val ?? null)
});

const activePlans = ref<RecurringPlan[]>([]);
const plansLoading = ref(false);

const FREQ_LABELS: Record<string, string> = {
  weekly: "每周",
  biweekly: "每两周",
  monthly: "每月"
};

const planLabel = (plan: RecurringPlan) =>
  `${plan.position_name || plan.symbol} · ${FREQ_LABELS[plan.frequency] || plan.frequency} ¥${(
    plan.amount / 100
  ).toFixed(2)}`;

async function loadPlans() {
  if (!props.planPicker) return;
  plansLoading.value = true;
  try {
    const res = await listRecurringPlans("active");
    activePlans.value = res.data || [];
  } catch {
    // 计划列表只是辅助信息：取不到时不阻断正常买入
    activePlans.value = [];
  } finally {
    plansLoading.value = false;
  }
}

// 选中标的恰好匹配一个在投计划时自动带出，减少一次选择；已手动选过不覆盖
watch(
  () => props.symbol,
  symbol => {
    if (!props.planPicker || !symbol || planIdModel.value) return;
    const matches = activePlans.value.filter(p => p.symbol === symbol);
    if (matches.length === 1) emit("update:planId", matches[0].id);
  }
);

onMounted(loadPlans);
</script>
