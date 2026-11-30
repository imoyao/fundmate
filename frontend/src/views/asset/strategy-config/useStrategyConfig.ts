// src/views/asset/strategy-config/useStrategyConfig.ts
/**
 * 「策略配置」页数据层，拆成两半：
 *
 * - `useAllocationTargets`：目标配比（唯一会写库的一块），组合详情页也用它；
 * - `useStrategyDiagnosis`：策略引擎诊断 / 行为反推（只读，家庭级口径）。
 *
 * WHY 拆成两个而不是一个（2026-11-30）
 *     组合详情页只需要「这一档目标配比」，不需要策略诊断。合成一个 composable 会让
 *     打开一个组合就顺带拉一遍全家的引擎诊断，且全局刷新时也重取——白跑三次请求。
 *     拆开后各自的 `usePageRefresh` 只订阅自己那部分。
 *
 * WHY 从 `inventory/useInventoryData.ts` 独立出来
 *     这四份数据与「把已经发生的事落库」的盘点页没有关系（`navigation-ia.md` §七）。
 *     原先它挂在盘点页的折叠区里，既让盘点页名实不符，又把唯一的写入口
 *     （目标配比）藏进了一个默认收起的折叠块。
 *
 * 失败只置 `error` 标志、不写 0 值：0 是「真的为零」的语义，
 * 拿它当「取不到」会让人误读成「没有偏离 / 没有信号」。
 */
import { ref, type Ref } from "vue";
import { ElMessage } from "element-plus";
import {
  getAllocation,
  getEngineBehavior,
  getEngineDiagnosis,
  getEngineStrategies,
  refreshStrategyReminders,
  saveAllocation as putAllocation,
  type AllocationData,
  type AllocationTargetInput,
  type BehaviorData,
  type DiagnosisData,
  type EngineStrategyMeta
} from "@/api/strategyEngine";
import { usePageRefresh } from "@/composables/usePageRefresh";

/**
 * 目标配比（读写）。
 *
 * @param portfolioId 组合作用域：`null` = 家庭级。
 *
 *   传 `null` 时读写的是「家庭默认那一套」目标；传组合 id 时读写该组合自己的目标。
 *   两套互不覆盖（`target_allocations.portfolio_id` 为 0 即家庭默认），
 *   所以切档不会悄悄改掉另一档的目标。
 */
export function useAllocationTargets(portfolioId?: Ref<number | null>) {
  const allocation = ref<AllocationData | null>(null);
  const allocationLoading = ref(false);
  const allocationError = ref(false);
  /** 保存中：只锁保存按钮，不遮挡列表 */
  const allocationSaving = ref(false);
  /** 「立即检查提醒」进行中 */
  const reminderRefreshing = ref(false);

  /** 当前作用域；未传参数时恒为家庭级 */
  function scope(): number | null {
    return portfolioId?.value ?? null;
  }

  async function loadAllocation() {
    allocationLoading.value = true;
    try {
      const res = await getAllocation(undefined, scope());
      allocation.value = res.data;
      allocationError.value = false;
    } catch (e) {
      console.error("加载目标配比失败", e);
      allocationError.value = true;
    } finally {
      allocationLoading.value = false;
    }
  }

  /**
   * 保存目标配比（整体覆盖语义，只覆盖当前作用域）。
   *
   * 刻意**不 catch**：失败提示由 http 拦截器统一给出，这里吞掉反而会让人以为保存成功。
   * `finally` 只负责解锁按钮。
   */
  async function saveTargets(items: AllocationTargetInput[]) {
    allocationSaving.value = true;
    try {
      const res = await putAllocation(items, scope());
      allocation.value = res.data;
      ElMessage.success(
        `已保存 ${res.data.saved_count ?? items.length} 条目标配比`
      );
    } finally {
      allocationSaving.value = false;
    }
  }

  /**
   * 立即检查提醒：跑一次偏离扫描并写站内通知。
   * 同样不 catch —— 失败提示交给拦截器。
   */
  async function refreshReminders() {
    reminderRefreshing.value = true;
    try {
      const res = await refreshStrategyReminders();
      const created = res.data?.created ?? 0;
      if (created > 0) {
        ElMessage.success(`新增 ${created} 条提醒，可在右上角铃铛查看`);
      } else {
        ElMessage.info("当前没有越线的配比");
      }
    } finally {
      reminderRefreshing.value = false;
    }
  }

  // 持仓 / 账户变更后（导入、记账等）目标配比要跟着变
  usePageRefresh(() => {
    void loadAllocation();
  });

  return {
    allocation,
    allocationLoading,
    allocationError,
    allocationSaving,
    reminderRefreshing,
    loadAllocation,
    saveTargets,
    refreshReminders
  };
}

/**
 * 策略引擎诊断 / 行为反推（只读，**家庭级口径**）。
 *
 * 引擎接口不带作用域参数：规则在全部持仓上跑。要在页面上说清这一点，
 * 否则「切到组合却看到全家的信号」就是一次静默错口径（#2595 形态）。
 */
export function useStrategyDiagnosis() {
  const diagnosis = ref<DiagnosisData | null>(null);
  const behavior = ref<BehaviorData | null>(null);
  /** 策略元信息：把 `strategy_code` 翻成策略名，避免直接把英文码甩给用户 */
  const strategies = ref<EngineStrategyMeta[]>([]);
  const diagnosisLoading = ref(false);
  const diagnosisError = ref(false);

  async function loadDiagnosis() {
    diagnosisLoading.value = true;
    try {
      const [strategyRes, diagnosisRes, behaviorRes] = await Promise.all([
        getEngineStrategies(),
        getEngineDiagnosis(),
        getEngineBehavior()
      ]);
      strategies.value = strategyRes.data ?? [];
      diagnosis.value = diagnosisRes.data ?? null;
      behavior.value = behaviorRes.data ?? null;
      diagnosisError.value = false;
    } catch (e) {
      console.error("加载策略诊断失败", e);
      diagnosisError.value = true;
    } finally {
      diagnosisLoading.value = false;
    }
  }

  usePageRefresh(() => {
    void loadDiagnosis();
  });

  return {
    diagnosis,
    behavior,
    strategies,
    diagnosisLoading,
    diagnosisError,
    loadDiagnosis
  };
}
