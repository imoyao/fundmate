<!--
  ClearedCycleDrawer · 一轮持仓的明细抽屉

  三处入口共用（账户详情页 / 产品详情页 / 复盘页），只认一个 `ClearedCycle` 入参。

  ## 取数：优先用调用方带来的，缺 legs 才按 symbol 补一次

  账户页 / 产品页的列表请求已经带 `include_legs`，抽屉直接用，**不再发请求**——
  同一份数据两处取，参数一漂就出现「列表说 +594、抽屉说 +612」这种对不上的账。

  复盘页的表格是全家庭 300+ 轮的横向视图，为它常驻 `include_legs` 会白送几百 KB；
  所以那条路径上 `cycle.legs` 为空，这里按 `symbol` 补一次（单标的，代价可控），
  再按 `identity + cycle_number` 找回同一轮。找不到就退回入参、如实显示「未取到
  逐笔数据」——**不编一份逐笔出来**。

  ## 形态

  沿用 `ProductDrawer` 外壳（docs/design/product-detail-drawer.md）：宽度、两条线、
  区块标题语言都收在外壳里，这里只填「抽屉内容」。App 截图 2 的「总盈亏 / 持股天数
  / 流水明细」在 Web 上就是「锚点主数字 + 概况格 + 逐笔竖排」。

  ## 文案上的硬约束（`is_open`）

  - 已清仓 → 锚点叫「本轮已实现盈亏」；
  - 进行中 → 锚点叫「已落袋盈亏」，副行给「剩余 X 份」。
  进行中的 `realized_pnl` 只是**已卖部分**的钱，叫成「本轮盈亏」等于提前结算。
-->
<template>
  <ProductDrawer
    :model-value="modelValue"
    :name="view?.name || view?.symbol"
    :symbol="view?.symbol"
    :asset-type="null"
    :detail-available="true"
    detail-hint="这一轮的价格与份额均来自流水快照，可回流水页逐笔核对"
    :disclaimer="PRODUCT_DISCLAIMER"
    @update:model-value="emit('update:modelValue', $event)"
    @detail="goDetail"
  >
    <template #anchor>
      <div class="ccd-anchor">
        <MoneyDisplay
          :value="view?.realized_pnl ?? null"
          size="lg"
          show-sign
          auto-color
        />
        <div class="ccd-anchor__sub">
          <span class="ccd-anchor__label">{{ anchorLabel }}</span>
          <RiseFallText
            v-if="view?.pnl_pct !== null && view?.pnl_pct !== undefined"
            :value="view.pnl_pct"
            size="sm"
          />
          <span v-if="anchorExtra" class="ccd-anchor__extra">
            {{ anchorExtra }}
          </span>
        </div>
      </div>
    </template>

    <DrawerSection title="轮次概况">
      <dl class="ccd-grid">
        <div class="ccd-grid__cell">
          <dt>首买</dt>
          <dd>{{ view?.first_buy_date || "--" }}</dd>
        </div>
        <div class="ccd-grid__cell">
          <dt>末卖</dt>
          <dd>{{ view?.last_sell_date || "进行中" }}</dd>
        </div>
        <div class="ccd-grid__cell">
          <dt>买入</dt>
          <dd>
            {{ view?.buy_count ?? 0 }} 笔 · ¥{{
              formatAmount(view?.total_buy_amount ?? 0)
            }}
          </dd>
        </div>
        <div class="ccd-grid__cell">
          <dt>卖出</dt>
          <dd>
            {{ view?.sell_count ?? 0 }} 笔 · ¥{{
              formatAmount(view?.total_sell_amount ?? 0)
            }}
          </dd>
        </div>
        <div v-if="view?.dividend_total" class="ccd-grid__cell">
          <dt>现金分红</dt>
          <dd>¥{{ formatAmount(view.dividend_total) }}</dd>
        </div>
        <div
          v-if="
            view?.avg_holding_days !== null &&
            view?.avg_holding_days !== undefined
          "
          class="ccd-grid__cell"
        >
          <!-- 进行中的轮次只统计**已卖出**那部分份额的持有天数（剩余份额还没卖，
               没有天数可言）；标签必须跟着改，否则会被读成「这一轮已持有多少天」 -->
          <dt>{{ view?.is_open ? "已卖部分持有" : "持有天数" }}</dt>
          <dd>{{ fmtHoldingDays(view.avg_holding_days) }}</dd>
        </div>
        <div v-if="view?.ledger_names?.length" class="ccd-grid__cell">
          <dt>账户</dt>
          <dd>{{ view.ledger_names.join("、") }}</dd>
        </div>
        <div v-if="postClearText" class="ccd-grid__cell">
          <dt>清仓后</dt>
          <dd>{{ postClearText }}</dd>
        </div>
      </dl>
    </DrawerSection>

    <DrawerSection title="逐笔明细">
      <template #action>
        <span class="ccd-action">
          共 {{ view?.trade_count ?? 0 }} 笔
          <el-button
            v-if="view?.symbol"
            text
            size="small"
            @click="goTransactions"
          >
            在流水中查看
          </el-button>
        </span>
      </template>

      <el-skeleton v-if="loadingLegs" :rows="2" animated />
      <ClearedCycleLegs v-else-if="view?.legs?.length" :legs="view.legs" />
      <p v-else class="ccd-empty">未取到逐笔数据（该轮可能只有聚合结果）</p>
    </DrawerSection>
  </ProductDrawer>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import MoneyDisplay from "@/components/MoneyDisplay/index.vue";
import RiseFallText from "@/components/RiseFallText/index.vue";
import ProductDrawer from "@/components/ProductDrawer/index.vue";
import DrawerSection from "@/components/ProductDrawer/DrawerSection.vue";
import { PRODUCT_DISCLAIMER } from "@/components/ProductDrawer/disclaimer";
import { formatAmount } from "@/utils/currency";
import { resolveDetailPath } from "@/utils/productDetailNav";
import { errorMessageOf } from "@/utils/errorMessage";
import { getClearedCycles, type ClearedCycle } from "@/api/summary";
import { fmtHoldingDays } from "./helpers";
import ClearedCycleLegs from "./ClearedCycleLegs.vue";

defineOptions({ name: "ClearedCycleDrawer" });

const props = defineProps<{
  modelValue: boolean;
  cycle: ClearedCycle | null;
}>();

const emit = defineEmits<{
  "update:modelValue": [value: boolean];
}>();

const router = useRouter();

/** 补取回来的同一轮（带 legs）。null = 没补 / 没找到，此时回退到入参 */
const fetched = ref<ClearedCycle | null>(null);
const loadingLegs = ref(false);
let reqSeq = 0;

/** 展示用的那一份：补取成功用补的，否则用调用方给的 */
const view = computed<ClearedCycle | null>(() => fetched.value ?? props.cycle);

/**
 * 入参变了就丢掉补取结果——否则换一行时，新行会短暂显示上一行的逐笔。
 * 关抽屉时也清（下次打开重新判断要不要补）。
 */
watch(
  () => [props.modelValue, props.cycle] as const,
  ([visible, cycle]) => {
    fetched.value = null;
    if (!visible || !cycle) return;
    if (cycle.legs?.length) return; // 调用方已带，直接用
    void loadLegs(cycle);
  },
  { immediate: true }
);

/**
 * 按 symbol 补一次逐笔（仅复盘页会走到）。
 *
 * 用 `identity + cycle_number` 认轮，不用 `symbol` 字面量：同一标的的写法变体
 * （`HK00700` / `00700.HK`）在流水里真实并存，字面量对不上。
 */
const loadLegs = async (cycle: ClearedCycle) => {
  const seq = ++reqSeq;
  loadingLegs.value = true;
  try {
    const res = await getClearedCycles({
      symbol: cycle.symbol,
      include_legs: true,
      include_open: true,
      include_post_clear: true
    });
    if (seq !== reqSeq) return;
    const all = [
      ...(res?.data?.cycles ?? []),
      ...(res?.data?.open_cycles ?? [])
    ];
    const identity = cycle.identity || cycle.symbol;
    const hit = all.find(
      item =>
        (item.identity || item.symbol) === identity &&
        item.cycle_number === cycle.cycle_number
    );
    // 找不到就留 null，让界面显示「未取到逐笔数据」——不拿近似轮次顶替
    fetched.value = hit ?? null;
  } catch {
    if (seq === reqSeq) fetched.value = null;
  } finally {
    if (seq === reqSeq) loadingLegs.value = false;
  }
};

/** 进行中的轮次不能叫「本轮盈亏」——那笔钱还没结算完，见文件头 */
const anchorLabel = computed(() =>
  view.value?.is_open ? "已落袋盈亏（未清仓）" : "本轮已实现盈亏"
);

const anchorExtra = computed(() => {
  const c = view.value;
  if (!c?.is_open) return "";
  const shares = c.open_shares ?? 0;
  return `剩余 ${shares.toLocaleString("zh-CN")} 份`;
});

/**
 * 清仓后涨跌幅：只在后端真给了数时展示。
 *
 * `post_clear_pct` 为 null 有四种原因（无锚点净值 / 无后续净值 / 无场所 / 未请求），
 * 抽屉里**不逐条解释**，只统一写「算不出」——四种原因的处置动作都是「去看净值有没有
 * 更新」，拆开讲反而让一行格子变成技术报告。
 */
const postClearText = computed(() => {
  const c = view.value;
  if (!c || c.is_open) return "";
  if (c.post_clear_pct === null || c.post_clear_pct === undefined) {
    return c.post_clear_status ? "算不出" : "";
  }
  const pct = `${c.post_clear_pct > 0 ? "+" : ""}${c.post_clear_pct.toFixed(2)}%`;
  return c.post_clear_as_of ? `${pct}（截至 ${c.post_clear_as_of}）` : pct;
});

const goTransactions = () => {
  const symbol = view.value?.symbol;
  if (!symbol) return;
  emit("update:modelValue", false);
  void router.push({ path: "/transactions", query: { symbol } });
};

/** 先关抽屉再跳（沿用四个入口的既有范式：抽屉留着会在详情页上再盖一层） */
const goDetail = async () => {
  const symbol = view.value?.symbol;
  if (!symbol) return;
  try {
    const path = await resolveDetailPath({ symbol });
    if (!path) {
      ElMessage.info("该品类暂无详情页");
      return;
    }
    emit("update:modelValue", false);
    void router.push(path);
  } catch (e) {
    ElMessage.error(errorMessageOf(e) || "打开详情页失败");
  }
};
</script>

<style scoped>
.ccd-anchor {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.ccd-anchor__sub {
  display: flex;
  gap: var(--space-2, 8px);
  align-items: baseline;
  font-size: var(--el-font-size-small, 13px);
  color: var(--text-secondary);
}

.ccd-anchor__label {
  color: var(--text-tertiary-ink);
}

.ccd-anchor__extra {
  color: var(--text-secondary);
}

.ccd-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-3, 12px) var(--space-4, 16px);
  margin: 0;
}

.ccd-grid__cell {
  min-width: 0;
}

.ccd-grid dt {
  margin: 0 0 2px;
  font-size: var(--el-font-size-small, 13px);
  color: var(--text-tertiary-ink);
}

.ccd-grid dd {
  margin: 0;
  font-size: var(--el-font-size-base, 14px);
  color: var(--text-primary);
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
}

.ccd-action {
  display: inline-flex;
  gap: var(--space-2, 8px);
  align-items: center;
  font-size: var(--el-font-size-small, 13px);
  color: var(--text-tertiary-ink);
}

.ccd-empty {
  margin: 0;
  font-size: var(--el-font-size-small, 13px);
  color: var(--text-tertiary-ink);
}
</style>
