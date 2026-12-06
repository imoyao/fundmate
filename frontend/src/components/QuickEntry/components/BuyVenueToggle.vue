<template>
  <el-form-item v-if="visible" label="交易场所">
    <div class="w-full">
      <el-radio-group v-model="mode">
        <el-radio-button value="exchange">场内</el-radio-button>
        <el-radio-button value="otc">场外申购（按净值）</el-radio-button>
      </el-radio-group>
      <div v-if="mode === 'otc'" class="text-xs mt-1 otc-hint">
        按确认净值成交，份额可以不是 100 的整数倍（如 390 份）， 记在「{{
          strippedSymbol
        }}」这个场外身份上；之后可通过「转托管」迁入场内卖出。
      </div>
    </div>
  </el-form-item>
</template>

<script setup lang="ts">
import { computed } from "vue";
import type { SecurityOption } from "../composables/useSecuritySearch";
import {
  stripExchangePrefix,
  supportsVenueToggle,
  type VenueMode
} from "../venueOption";

/**
 * 买入场所切换（转托管设计 §4）：股票账户搜到场内 LOF / ETF 后，把**交易身份**
 * 改写成「场外形」（裸码 + type='fund'），申购按净值成交。
 *
 * 本组件只持有一个 `VenueMode`，身份派生交给父层（`venueOption.resolveTradeOption`）。
 * 为什么不在这里改写选项对象再回流：`el-select` 用 `symbol` 当 `value-key`，
 * 改写 `symbol` 会让选中项匹配不到候选而显示为空，而开关自身的显示条件又依赖
 * 「带前缀的 symbol」——点一下就会把自己藏掉。详见 `venueOption.ts` 文件头。
 */
const props = defineProps<{
  /** 搜索原形（永远是带前缀的场内形态，不随场所改写） */
  option: SecurityOption | null;
  ledgerType?: string;
}>();

/** 选中场所：场内 / 场外申购 */
const mode = defineModel<VenueMode>({ required: true });

const visible = computed(() =>
  supportsVenueToggle(props.option, props.ledgerType)
);
const strippedSymbol = computed(() =>
  stripExchangePrefix(props.option?.symbol ?? "")
);
</script>

<style scoped>
.otc-hint {
  color: var(--text-tertiary-ink);
}
</style>
