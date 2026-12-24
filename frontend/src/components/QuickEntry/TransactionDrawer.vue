<template>
  <el-drawer
    v-model="visible"
    size="480px"
    direction="rtl"
    destroy-on-close
    :close-on-click-modal="false"
    :before-close="onBeforeClose"
    @closed="resetForm"
  >
    <template #header>
      <div class="flex items-center justify-between w-full">
        <span>记录交易</span>
        <el-tooltip
          content="导入持仓快照/交易流水、查看全部持仓"
          placement="bottom"
        >
          <el-button
            link
            size="small"
            class="text-gray-400 hover:text-primary"
            @click="goToInventory"
          >
            去全面盘点 >
          </el-button>
        </el-tooltip>
        <el-tooltip
          content="前往对账中心做 AI 识别（完整页核对），结果进对账草稿"
          placement="bottom"
        >
          <el-button
            link
            size="small"
            class="text-gray-400 hover:text-primary"
            @click="goToAiRecognize"
          >
            AI 识别 >
          </el-button>
        </el-tooltip>
      </div>
    </template>

    <!-- 操作类型切换 -->
    <el-tabs v-model="opType" class="mb-2" @tab-change="onTabChange">
      <el-tab-pane label="买入" name="buy" />
      <el-tab-pane label="卖出" name="sell" />
    </el-tabs>

    <!-- 复杂操作引导：分红 / 送股 / 债券兑付 / 转托管 / 转换 / 定投**都不在**记一笔。
         它们要么金额口径特殊（兑付按到账净额、分红不产生成交价），要么是多步向导
         （转换三步 + 回执、转托管要选两侧身份），塞进「两个字段随手记」只会录错。
         这里给出口而不是把它们都做进抽屉——抽屉的职责是快，不是全。 -->
    <div class="mb-4 text-xs" :style="{ color: 'var(--text-tertiary-ink)' }">
      分红 / 送股 / 债券兑付 / 转托管 / 转换 / 定投 →
      <el-button link size="small" @click="goToManualEntry">
        去完整记账
      </el-button>
    </div>

    <!-- 买入表单 -->
    <BuyForm
      v-if="opType === 'buy'"
      ref="buyFormRef"
      :ledgers="ledgers"
      :ledgers-error="ledgersError"
      @submit-success="onSubmitSuccess"
      @accounts-changed="loadLedgers"
    />

    <!-- 卖出表单 -->
    <SellForm
      v-if="opType === 'sell'"
      ref="sellFormRef"
      :ledgers="ledgers"
      @submit-success="onSubmitSuccess"
    />

    <template #footer>
      <el-button @click="visible = false">取消</el-button>
      <el-button type="primary" :loading="submitting" @click="handleSubmit">
        确认记账
      </el-button>
    </template>
  </el-drawer>
</template>

<script setup lang="ts">
import { ref, computed, watch } from "vue";
import { useRouter } from "vue-router";
import { useUnsavedChangesGuard } from "@/composables/useUnsavedChangesGuard";
import BuyForm from "./BuyForm.vue";
import SellForm from "./SellForm.vue";
import {
  useQuickEntry,
  useQuickEntrySubmit
} from "@/composables/useQuickEntry";

const router = useRouter();

const props = defineProps<{ modelValue: boolean }>();

const emit = defineEmits<{
  (e: "update:modelValue", value: boolean): void;
  (e: "submitted"): void;
}>();

// ── 未保存离开保护（#1853）──
// 脏状态住在 BuyForm / SellForm 内部（两者各自 expose isDirty），父组件只能间接读。
//
// **更正**（#1853 关档后经真实浏览器走查发现）：`el-drawer` **是有** `before-close` 的
// ——`drawer.d.ts:47` 声明了 `beforeClose: DialogBeforeCloseFn`，Drawer 直接复用了 Dialog
// 的 API。之前写的「el-drawer 没有 before-close」是错的，代价是 ESC / 关闭按钮
// 绕过 `v-model` setter 直接把抽屉关掉（实测：弹了确认框，点「继续编辑」抽屉仍被关）。
//
// 现在两条都挂：
//   · `before-close` —— 拦 Element Plus 自己触发的关闭（关闭按钮 / ESC / 点遮罩）
//   · `v-model` setter —— 兜住**程序化** close（底部「取消」走不到 before-close）
const isDirty = computed(() => {
  const form = opType.value === "buy" ? buyFormRef.value : sellFormRef.value;
  return form?.isDirty === true;
});

const { confirmDiscard, onBeforeClose } = useUnsavedChangesGuard(
  () => isDirty.value,
  {
    message: "交易表单已填写，确定放弃吗？"
  }
);

/** 确认通过后的放行标志：只对本次 emit 生效，避免后续关闭被误拦 */
const allowClose = ref(false);

const visible = computed({
  get: () => props.modelValue,
  set: val => {
    if (!val && !allowClose.value && isDirty.value) {
      void confirmDiscard().then(ok => {
        if (!ok) return;
        allowClose.value = true;
        emit("update:modelValue", false);
        allowClose.value = false;
      });
      return;
    }
    emit("update:modelValue", val);
  }
});

const opType = ref<"buy" | "sell">("buy");
const buyFormRef = ref<InstanceType<typeof BuyForm>>();
const sellFormRef = ref<InstanceType<typeof SellForm>>();

const { ledgers, error: ledgersError, loadLedgers } = useQuickEntry();
const { submitting, handleSubmit, emitRefresh, resetForms } =
  useQuickEntrySubmit(opType, buyFormRef, sellFormRef);

watch(visible, val => {
  if (val) {
    document.body.classList.add("drawer-open");
    loadLedgers();
  } else {
    document.body.classList.remove("drawer-open");
  }
});

function onTabChange() {} // v-if 自动重置

function onSubmitSuccess() {
  // 先清脏再关：保存成功后表单仍是脏的，而关闭走的是 v-model setter——
  // 不先清就会弹「确定放弃吗？」（`resetForm` 挂在 @closed 上，跑在关闭之后）。
  resetForms();
  visible.value = false;
  emit("submitted");
  emitRefresh();
}

function resetForm() {
  opType.value = "buy";
  resetForms();
}

function goToInventory() {
  // #936：此前只关抽屉、不跳转，按钮点了没反应。全面盘点是导入与持仓的集中入口
  // （导入持仓快照 / 导入交易流水 / 持仓明细），故关抽屉后跳过去。
  visible.value = false;
  router.push("/inventory");
}

/**
 * 复杂操作出口：跳到「完整记账」页（`/investment/manual`）。
 *
 * 走 `visible.value = false` 而不是直接 router.push：抽屉的 setter 挂着未保存守卫，
 * 填了一半的买入表单要先问一次「放弃吗」。绕过它等于把用户刚敲的数字静默丢掉。
 */
function goToManualEntry() {
  visible.value = false;
  router.push("/investment/manual");
}

/**
 * AI 识别出口：跳**导入向导**（带 `?ai=1` 直接落在 Step 1 的 AI 档）。
 *
 * 此前在 480px 抽屉上叠 width=min(720px,100vw-32px) 的弹窗，弹窗比抽屉还宽；
 * 10 列预览表合计 1140px > 720px 必然横滚，而逐行核对金额/日期正是这流程的核心。
 * 抽屉职责是「快」，识别+核对是重任务，交给完整页。
 *
 * 落点为何是导入向导而不是对账中心：AI 识别是**录入**（把外部数据搬进来），
 * 对账中心是**处理待办**（把账上已有但对不上的修好）。识别完的行要进预览核对、
 * 再确认入库——这条路径在导入向导里是完整的（可编辑 / 批修 / 基金匹配 / 勾选）。
 *
 * 与 goToManualEntry / goToInventory 同构：走 `visible.value = false` 触发守卫，
 * 填了一半的表单先问「放弃吗」，不能绕过 setter 静默丢用户数据。
 */
function goToAiRecognize() {
  visible.value = false;
  router.push({ name: "InvestmentImport", query: { ai: "1" } });
}
</script>

<style scoped>
/* 保持原样式 */
:deep(.el-drawer__footer) {
  position: sticky;
  bottom: 0;
  z-index: 10;
  padding-top: 12px;
  background: var(--bg-card);
  border-top: 1px solid var(--border-default);
}

:deep(.el-drawer__body) {
  padding: 20px;
}
</style>
