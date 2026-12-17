<template>
  <ProductDrawer
    :model-value="visible"
    :name="positionData?.name"
    :symbol="positionData?.symbol"
    :asset-type="positionData?.asset_type"
    :type-label="positionData?.type_label"
    :detail-available="detailAvailable"
    :detail-hint="
      detailAvailable ? '查看完整资料、持仓与历史记录' : '该品类暂无详情页'
    "
    :detail-loading="detailLoading"
    :disclaimer="PRODUCT_DISCLAIMER"
    :instant-close="instantClose"
    @update:model-value="emit('update:visible', $event)"
    @detail="goDetail"
  >
    <!-- 锚点：持仓市值（24/600），副行是持仓盈亏 + 盈亏率（同一件事的绝对值与比率） -->
    <template #anchor>
      <MoneyDisplay
        :value="anchor.value"
        size="lg"
        :show-sign="false"
        :auto-color="false"
      />
      <div v-if="anchor.hasSub" class="pd-anchor__sub">
        <template v-if="anchor.pnl != null || anchor.pnlRate != null">
          <span>持仓盈亏</span>
          <MoneyDisplay
            v-if="anchor.pnl != null"
            :value="anchor.pnl"
            size="sm"
          />
          <RiseFallText
            v-if="anchor.pnlRate != null"
            :value="anchor.pnlRate"
            size="sm"
          />
        </template>
        <template v-else-if="anchor.xirrLoading">
          <span>年化收益率 计算中…</span>
        </template>
        <template v-else>
          <span>年化收益率</span>
          <span :style="{ color: xirrColor(anchor.xirr) }">
            {{ formatXirr(anchor.xirr) }}
          </span>
        </template>
      </div>
    </template>

    <!-- 键值网格：份额 / 成本 / 净值 / 时长 / 年化（市值与盈亏已升到锚点） -->
    <DrawerSection title="持仓概况">
      <!-- 重算入口（#3127）：回补关联只改归属不改份额，这里是把两者对齐的唯一出口
           校准入口：份额被错误清仓/锚点写错时，用户按账单填真实份额即可改回来，无需改库 -->
      <template #action>
        <el-button text size="small" @click="calibrationVisible = true">
          按账单校准份额
        </el-button>
        <el-button
          text
          size="small"
          :loading="recomputing"
          @click="confirmRecompute"
        >
          按流水重算份额
        </el-button>
      </template>
      <PositionSummaryGrid
        :position-data="positionData"
        :xirr="xirr"
        :loading-xirr="loadingXirr"
      />
    </DrawerSection>

    <!-- 交易明细（抽屉 destroy-on-close：打开即取数，关闭即重置） -->
    <PositionTransactionsList
      :position-id="positionData?.id"
      :asset-type="positionData?.asset_type"
      :symbol="positionData?.symbol"
      :position-name="positionData?.name"
      :is-fund="isFund"
      @changed="handleTxnChanged"
    />
  </ProductDrawer>

  <!-- 按账单校准份额：覆盖被错误写入的锚点（含 0 清仓锚点），无需数据库权限 -->
  <ShareCalibrationDialog
    v-model="calibrationVisible"
    :position="positionData"
    :ledger-id="ledgerId"
    @calibrated="handleCalibrated"
  />
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { ElMessage, ElMessageBox } from "element-plus";
import { getPositionXirr } from "@/api/performance";
import { recomputePositionShares } from "@/api/positions";
import { errorMessageOf } from "@/utils/errorMessage";
import MoneyDisplay from "@/components/MoneyDisplay/index.vue";
import RiseFallText from "@/components/RiseFallText/index.vue";
import ProductDrawer from "@/components/ProductDrawer/index.vue";
import DrawerSection from "@/components/ProductDrawer/DrawerSection.vue";
import { PRODUCT_DISCLAIMER } from "@/components/ProductDrawer/disclaimer";
import { resolveDetailPath } from "@/utils/productDetailNav";
import { isDetailAssetType } from "@/utils/productIdentity";
import PositionSummaryGrid from "./PositionSummaryGrid.vue";
import PositionTransactionsList from "./PositionTransactionsList.vue";
import ShareCalibrationDialog from "./shareCalibration/ShareCalibrationDialog.vue";
import {
  buildAnchor,
  formatXirr,
  isFundPosition,
  xirrColor,
  type PositionLike
} from "./positionSummaryModel";

/**
 * 持仓明细抽屉（#980 拆分）。
 *
 * 骨架（宽度 / 两条线 / 区块标题 / 唯一出口）全部由 `ProductDrawer` 承担；
 * 头部原先由 `PositionDrawerHeader.vue` 自绘，职责已并入外壳，该文件已删除。
 * 本文件只剩：跳详情的路由副作用、XIRR 取数、锚点与区块的编排。
 *
 * 已删除（设计 §6.1）：「历史价格与成本曲线（数据依赖 P1-20 定时任务同步）」
 * 空壳块——它把内部工单号写进界面，读起来像「图坏了」。
 */
const props = defineProps<{
  visible: boolean;
  positionData: PositionLike | null;
  /** 账户 id：按账单校准份额要按 ledger_id + symbol 定位持仓，缺它无法校准 */
  ledgerId?: number | null;
}>();

const emit = defineEmits<{
  "update:visible": [value: boolean];
  /** 抽屉内改/删了交易：份额与成本已被后端重算，外层要刷新持仓行与概览 */
  changed: [id: number | undefined];
}>();

/** 交易变更后：份额变了年化要重算，同时把刷新信号抛给详情页 */
function handleTxnChanged(id: number | undefined) {
  fetchXirr();
  emit("changed", id);
}

/** 按账单校准份额成功：份额/成本已改写，与交易变更同源刷新（锚点、年化、持仓行） */
const calibrationVisible = ref(false);
function handleCalibrated() {
  const id = Number(props.positionData?.id);
  handleTxnChanged(Number.isFinite(id) ? id : undefined);
}

/**
 * 按流水重算份额（#3127）。
 *
 * 为什么需要用户确认：这是写操作——份额与成本会被流水派生值覆盖。
 * 2026-11-16 起**不会清仓、也不会删行**：流水算到 0 / 负数时后端直接拒绝（那多半是
 * 缺了买入腿，而持仓可能才是对的）；要清仓请按账单把份额改成 0。
 */
const recomputing = ref(false);

async function confirmRecompute() {
  const pos = props.positionData;
  const id = Number(pos?.id);
  if (!Number.isFinite(id) || recomputing.value) return;
  try {
    await ElMessageBox.confirm(
      "将按该持仓名下的全部流水重算份额与成本（含快照锚点口径），只改份额、不新增流水。" +
        "若流水算出来是 0 或负数（多半缺了买入腿），系统会拒绝执行——那说明流水没记全，" +
        "请先核对流水，或按账单把份额改成 0 来清仓。",
      "按流水重算份额",
      {
        type: "warning",
        confirmButtonText: "重算",
        cancelButtonText: "取消"
      }
    );
  } catch {
    return; // 用户取消
  }
  recomputing.value = true;
  try {
    const res = await recomputePositionShares(id, "用户手动按流水重算");
    const d = res.data;
    if (d.deleted) {
      ElMessage.warning("该持仓既无流水也无快照锚点，空壳行已删除");
    } else if (d.changed) {
      ElMessage.success(
        `份额已重算：${d.quantity_before} → ${d.quantity_after} 份`
      );
    } else {
      ElMessage.info("重算后份额没有变化，已留审计记录");
    }
    handleTxnChanged(id);
  } catch (e) {
    ElMessage.error(errorMessageOf(e) || "重算份额失败");
  } finally {
    recomputing.value = false;
  }
}

const router = useRouter();
const detailLoading = ref(false);

/** 品类白名单单点判定：没有详情页就不渲染按钮，只留原因（§5） */
const detailAvailable = computed(() =>
  isDetailAssetType(props.positionData?.asset_type)
);

/** 跳详情页那一次关闭不播收起动画（否则与路由 fade-transform 交叠，见 `_pd.scss`） */
const instantClose = ref(false);
watch(
  () => props.visible,
  visible => {
    if (visible) instantClose.value = false;
  }
);

/**
 * 跳详情页（#1965）。
 *
 * 持仓行带 `asset_type` 但**没有 venue**（持仓表不存交易场所），故不传——
 * 由后端 resolve 按品类兜底（fund → OTC），不在前端编造场所。
 */
async function goDetail() {
  const pos = props.positionData;
  if (!pos?.symbol || detailLoading.value) return;
  detailLoading.value = true;
  try {
    const path = await resolveDetailPath({
      symbol: pos.symbol,
      assetType: pos.asset_type,
      market: pos.market
    });
    if (!path) {
      ElMessage.warning("该品类详情页暂未开放");
      return;
    }
    // 先关抽屉再跳（沿用 TransactionDrawer 的既有范式）
    instantClose.value = true;
    emit("update:visible", false);
    await router.push(path);
  } catch {
    ElMessage.warning("未找到该产品，可能已下架或代码有误");
  } finally {
    detailLoading.value = false;
  }
}

/** 基金类型判断（基金/货币基金） */
const isFund = computed(() => isFundPosition(props.positionData?.asset_type));

// 年化收益率（XIRR，#862 / #796）：单持仓维度，开抽屉时拉取
const loadingXirr = ref(false);
const xirr = ref<number | null>(null);

/** 锚点模型：主数值 + 副行（盈亏 / 盈亏率 / 年化兜底） */
const anchor = computed(() =>
  buildAnchor(props.positionData, xirr.value, loadingXirr.value)
);

async function fetchXirr() {
  const id = props.positionData?.id;
  if (!id) {
    xirr.value = null;
    return;
  }
  loadingXirr.value = true;
  try {
    const res = await getPositionXirr(id as number);
    const data = res?.data;
    // xirr 为小数（0.1234=12.34%）；无现金流/无法计算时后端可能不返回该字段
    xirr.value = typeof data?.xirr === "number" ? data.xirr : null;
  } catch {
    xirr.value = null;
  } finally {
    loadingXirr.value = false;
  }
}

// 监听抽屉打开事件，触发年化收益率加载（交易明细由子组件自取）
watch(
  () => props.visible,
  newVal => {
    if (newVal) {
      fetchXirr();
    }
  }
);
</script>
