import { computed, ref } from "vue";
import type BuyForm from "@/components/QuickEntry/BuyForm.vue";
import type SellForm from "@/components/QuickEntry/SellForm.vue";
import type DividendForm from "@/views/asset/investment/manual/DividendForm.vue";
import type BondConvertForm from "@/views/asset/investment/manual/BondConvertForm.vue";
import type BondRedeemForm from "@/views/asset/investment/manual/BondRedeemForm.vue";
import type ConversionForm from "@/views/asset/investment/manual/ConversionForm.vue";
import type VenueTransferForm from "@/views/asset/investment/manual/VenueTransferForm.vue";

/**
 * 完整记账页挂着的表单实例 + 「有没有填到一半的内容」。
 *
 * ## 为什么 ref 也放在这里
 *
 * 六个表单是 v-if / v-else-if 互斥渲染，同时最多挂一个。模板里 `ref="xxxRef"`
 * 依旧绑定返回值（`<script setup>` 顶层解构即可），但**判定逻辑必须和 ref 同处**：
 * 谁是「当前表单」这件事，模板、提交通道、预览、脏判定四处都要用同一份答案，
 * 分散写就会漂移（表现是「换了表单，预览还停在上一条」或「提交错通道」）。
 *
 * ## 未保存离开保护（#1891）
 *
 * 表单各自填到一半时切走，数据会静默丢失且无任何提示。BuyForm / SellForm 自带
 * `isDirty`，但此前**只有 TransactionDrawer 在读**——浮动快速录入那条路有保护，
 * 而手动记账页（更常填、更容易丢）整块漏掉了。DividendForm 连 `isDirty` 都没有，
 * 已一并补上（见该组件内注释）。
 *
 * 三个表单互斥渲染 ⇒ 未挂载的 ref 为 `undefined`，判定落到 false，`||` 组合安全。
 */
export function useManualForms() {
  const buyFormRef = ref<InstanceType<typeof BuyForm>>();
  const sellFormRef = ref<InstanceType<typeof SellForm>>();
  const dividendFormRef = ref<InstanceType<typeof DividendForm>>();
  const bondRedeemFormRef = ref<InstanceType<typeof BondRedeemForm>>();
  const bondConvertFormRef = ref<InstanceType<typeof BondConvertForm>>();
  const conversionFormRef = ref<InstanceType<typeof ConversionForm>>();
  const transferFormRef = ref<InstanceType<typeof VenueTransferForm>>();

  const isDirty = computed(
    () =>
      buyFormRef.value?.isDirty === true ||
      sellFormRef.value?.isDirty === true ||
      dividendFormRef.value?.isDirty === true ||
      bondRedeemFormRef.value?.isDirty === true ||
      bondConvertFormRef.value?.isDirty === true ||
      conversionFormRef.value?.isDirty === true ||
      transferFormRef.value?.isDirty === true
  );

  return {
    buyFormRef,
    sellFormRef,
    dividendFormRef,
    bondRedeemFormRef,
    bondConvertFormRef,
    conversionFormRef,
    transferFormRef,
    isDirty
  };
}
