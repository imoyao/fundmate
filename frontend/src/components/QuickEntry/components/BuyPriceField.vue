<template>
  <!-- 买入价格（#2990 拆自 BuyForm.vue）。
       拆出来的理由有两个：① BuyForm.vue 已顶在 400 行页面上限（issue #980），
       这个框连同注释会把它推过门槛；② 它与 BuyAmountField / BuyFeeField 同属
       「一个表单项 + 一句口径提示」，形态一致，留在父层反而破坏结构对称。

       这个框不是为了「多给一个输入」，而是唯一能让成交价与当日收盘价不同的入口：
       选中标的时 useBuySecuritySelection 会把当日收盘价回填进 form.price，
       而此前该值在界面上不可见、也不可改 —— 于是金额与份额被收盘价锁死，
       500 股必然等于 500×收盘价，打新中签价（发行价）根本填不进去。
       状态仍住父层——份额联动与提交都要读 form.price。 -->
  <el-form-item v-if="visible" :label="priceLabel" prop="price">
    <el-input-number
      v-model="priceModel"
      style="width: 100%"
      class="w-full"
      :controls="false"
      :min="0"
      :precision="priceInput.precision"
      :step="priceInput.step"
    />
    <div class="text-xs mt-1" style="color: var(--text-tertiary-ink)">
      {{ priceHint }}
    </div>
  </el-form-item>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { TRADE_FIELD_LABELS } from "@/constants";
import { priceInputMeta } from "@/utils/pricePrecision";

const props = defineProps<{
  price: number | undefined;
  /** 已选标的的类型；未选标的时为 undefined */
  securityType?: string;
}>();
const emit = defineEmits<{
  "update:price": [value: number | undefined];
}>();

const priceModel = computed({
  get: () => props.price,
  set: val => emit("update:price", val)
});

// 位数 / 步进按品种最小报价单位（股票 2 位、可转债·ETF 3 位、基金净值 4 位）。写死 2 位时
// el-input-number 边输边四舍五入，可转债 116.036 会变成 116.04 且无提示（#3120）。
const priceInput = computed(() => priceInputMeta(props.securityType));

const isFund = computed(() => props.securityType === "fund");
const priceLabel = computed(() =>
  isFund.value ? "成交价 / 净值" : TRADE_FIELD_LABELS.price
);
const priceHint = computed(() =>
  isFund.value
    ? "可按交割单填写成交价；留空则自动取当日净值"
    : "默认填入当日收盘价，可按实际成交价修改（打新中签请填中签价）"
);

// 可手填价格的品种：股票 / ETF / 可转债 / 基金。基金这一档是给交割单用的——
// LOF 场内成交价常与当日净值不同（如 163208 交割单 1.13 / 净值 1.1150），
// 净值拉不到时更需要手填。用户填过的值由 useBuyNavSync 锁定，不会被净值回填覆盖。
// 投顾组合（D70）与银行理财（D121）没有份额与价格概念，仍不显示。
const visible = computed(() => {
  const type = props.securityType;
  return Boolean(type) && type !== "portfolio" && type !== "bank_wealth";
});
</script>
