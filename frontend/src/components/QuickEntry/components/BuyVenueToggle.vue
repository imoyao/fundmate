<template>
  <el-form-item v-if="visible" label="交易场所">
    <div class="w-full">
      <el-radio-group v-model="venueMode">
        <el-radio-button value="exchange">场内</el-radio-button>
        <el-radio-button value="otc">场外申购（按净值）</el-radio-button>
      </el-radio-group>
      <div v-if="venueMode === 'otc'" class="text-xs mt-1 otc-hint">
        场外按确认净值成交，份额可以不是 100 的整数倍（如 390 份）；
        之后可通过「转托管」迁入场内卖出。
      </div>
    </div>
  </el-form-item>
</template>

<script setup lang="ts">
import { ref, watch, computed } from "vue";
import type { SecurityOption } from "../composables/useSecuritySearch";

/**
 * 买入场所切换（转托管设计 §4）：股票账户搜到场内 LOF / ETF 后，把身份改写成
 * 「场外形」（裸码 + type='fund'），申购按净值成交。
 *
 * 改写是**单向派生**：选项对象带 `otc` 标记回流入父层，父层据此同步表单字段；
 * 本组件持有改写前的原选项，切回「场内」时原样放回。新选中标的（父层换了
 * 对象且不是本组件发出的）自动复位为场内。
 */
const props = defineProps<{
  option: SecurityOption | null;
  ledgerType?: string;
}>();
const emit = defineEmits<{
  (e: "update:option", option: SecurityOption | null): void;
}>();

const venueMode = ref<"exchange" | "otc">("exchange");
/** 改写前的原始选项（场内形态），切回时用它 */
const original = ref<SecurityOption | null>(null);
/** 本组件最后一次发出的对象：父层回流的同一引用不算「新选择」 */
let lastEmitted: SecurityOption | null = null;

const visible = computed(
  () =>
    props.ledgerType === "stock" &&
    Boolean(props.option) &&
    ["etf", "fund"].includes(props.option!.type) &&
    /^(SH|SZ|BJ)/.test(props.option!.symbol)
);

watch(visible, v => {
  if (!v) venueMode.value = "exchange";
});

// 父层换了选项对象：若是本组件发出的回流则跳过，否则视为新选择、复位并记住原形
watch(
  () => props.option,
  opt => {
    if (opt === lastEmitted) return;
    original.value = opt ? { ...opt } : null;
    venueMode.value = "exchange";
  }
);

watch(venueMode, mode => {
  const base = original.value ?? props.option;
  if (!base) return;
  if (mode === "otc") {
    // 场外形：裸码 + fund（后端按 asset_type 推断场所 OTC，净值价天然在
    // 撮合区间之外——区间/整手校验已按 price_basis 分流，见 core/price_basis）
    const rewritten: SecurityOption = {
      ...base,
      symbol: base.symbol.replace(/^(SH|SZ|BJ)/, ""),
      type: "fund",
      market: "CN_A",
      otc: true
    };
    lastEmitted = rewritten;
    emit("update:option", rewritten);
  } else {
    lastEmitted = original.value;
    emit("update:option", original.value ? { ...original.value } : null);
  }
});
</script>

<style scoped>
.otc-hint {
  color: var(--text-tertiary-ink);
}
</style>
