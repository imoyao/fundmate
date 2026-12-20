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
import { computed, ref, type Ref } from "vue";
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
import {
  filterDiagnosisItems,
  type DiagnosisFocus,
  type StatusFilter
} from "./components/diagnosisModel";

/** 深链焦点的类型真源在 `diagnosisModel.ts`（纯函数模块），这里只为调用方便转出 */
export type { DiagnosisFocus };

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
   * 立即检查提醒：一次调用跑两段扫描（配比偏离 + 状态跃迁）并写站内通知。
   * 同样不 catch —— 失败提示交给拦截器。
   *
   * 文案区分两个分项：只说「新增 N 条提醒」会让用户不知道是哪一类；
   * `created == 0` 时也不能沿用旧文案「当前没有越线的配比」——引入信号段后它已不准确。
   */
  async function refreshReminders() {
    reminderRefreshing.value = true;
    try {
      const res = await refreshStrategyReminders();
      const created = res.data?.created ?? 0;
      const allocation = res.data?.allocation_created ?? 0;
      const signal = res.data?.signal_created ?? 0;
      if (created > 0) {
        ElMessage.success(
          `新增 ${created} 条提醒（配比 ${allocation}、状态变化 ${signal}），可在右上角铃铛查看`
        );
      } else {
        ElMessage.info("当前没有新的提醒");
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
 * 策略引擎诊断 / 行为反推（只读，**家庭级口径**），并承担筛选态与请求竞态。
 *
 * @param focus 深链焦点（可写）：`resetFilters` 会把它清空，提示条与高亮随之消失。
 *
 * 引擎接口不带作用域参数：规则在全部持仓上跑。要在页面上说清这一点，
 * 否则「切到组合却看到全家的信号」就是一次静默错口径（#2595 形态）。
 *
 * 状态归属（设计 §7.1，改之前先读）
 *     发请求的只有本 composable；组件（`StrategyFilterBar`）只 `emit`。
 *     理由：`loading` 与请求序号必须在**同一处**持有，否则会出现「旧响应关掉了新请求
 *     的 loading」——那是把两件互相关联的事拆到两个文件里的必然结果。
 *
 * 五条刻意的口径（都容易写错，且写错不报错）
 * 1. **默认全选 = 不传 `strategy`**：`selectedStrategyCodes` 为 `null` 表示「未初始化 /
 *    全选」。`strategies` 到达后回填成全选**只为让选择器显示成已选中**，不触发请求
 *    （事件驱动，不用 `watch`——用 `watch` 绑选中值的话，回填那一刻就会发一次请求）。
 * 2. **用户清空勾选不发请求**：后端 `getlist('strategy') or None` 会把空数组翻成「全量」，
 *    语义正好相反。空勾选在前端短路上处理成 `visibleItems = []`（走「筛选后无匹配」）。
 * 3. **只采纳最后一次响应**：序号是闭包变量（不放响应式），旧响应整段丢弃、连 loading
 *    都不碰。
 * 4. **行为画像失败不阻断诊断信号**：三个端点并发但按字段各自判定成败——真库上
 *    behavior 端 6～13s（诊断仅 2s），曾因它超时把整卡打成「加载失败」（2026-12-10）。
 *    它只降级自己的行为画像卡；`diagnosisError` 只由诊断请求决定。
 * 5. **焦点只在首屏与重置时生效**：有 `focus.strategy` 时首屏直接带 code 请求，
 *    不再「先全量再筛一次」——真库上全量诊断要读遍持仓净值序列，白跑一遍很贵。
 */
export function useStrategyDiagnosis(focus?: Ref<DiagnosisFocus | null>) {
  const diagnosis = ref<DiagnosisData | null>(null);
  const behavior = ref<BehaviorData | null>(null);
  /** 策略元信息：把 `strategy_code` 翻成策略名，避免直接把英文码甩给用户 */
  const strategies = ref<EngineStrategyMeta[]>([]);
  const diagnosisLoading = ref(false);
  const diagnosisError = ref(false);
  /** 行为画像失败：只降级独立的行为画像卡，诊断信号照常渲染 */
  const behaviorError = ref(false);

  /** 当前勾选的策略 code；`null` = 未初始化/全选（此时请求不传 `strategy`） */
  const selectedStrategyCodes = ref<string[] | null>(null);
  /** 状态档：全部 / 只看需关注（纯本地过滤，不发请求） */
  const statusFilter = ref<StatusFilter>("all");
  /** 请求序号：只放闭包，不放响应式（它不是视图状态） */
  let requestSeq = 0;

  /** 深链带来的策略 code（无则 null）——决定首屏请求带不带 `strategy` */
  const focusStrategy = computed<string | null>(
    () => focus?.value?.strategy || null
  );
  /** 深链带来的标的（无则 null）——只影响高亮与滚动，不影响请求 */
  const highlightSymbol = computed<string | null>(
    () => focus?.value?.symbol || null
  );

  /** 用户把勾选清空了：不发请求，视图按「筛选后无匹配」处理 */
  const selectionEmpty = computed(
    () =>
      selectedStrategyCodes.value !== null &&
      selectedStrategyCodes.value.length === 0
  );

  /**
   * 可见条目 = 诊断结果经状态档过滤。
   *
   * 勾选被清空时直接给空数组：这是唯一能表达「筛什么都没匹配」的写法——
   * 空数组请求会被后端翻成「全量」，所以这里必须在前端短路。
   */
  const visibleItems = computed(() =>
    selectionEmpty.value
      ? []
      : filterDiagnosisItems(diagnosis.value?.items ?? [], statusFilter.value)
  );

  /** 全部可选策略 code（`strategies` 未到时为空数组） */
  function allStrategyCodes(): string[] {
    return strategies.value.map(item => item.code);
  }

  /**
   * 当前是否已是「全选」。
   *
   * 不能只判 `=== null`：首屏回填之后 `selectedStrategyCodes` 是一个与全部 code
   * 等长的数组，用它判会得出「不是全选」，于是每次重置都白打一次全量诊断
   * （真库上要读全持仓净值序列）。
   */
  function isAllSelected(): boolean {
    const all = allStrategyCodes();
    const current = selectedStrategyCodes.value;
    if (current === null) return true;
    if (current.length !== all.length) return false;
    const allowed = new Set(all);
    return current.every(code => allowed.has(code));
  }

  /** 程序回填选择（**只赋值、不发请求**）。回填不等于用户交互。 */
  function syncSelection(codes: string[]): void {
    selectedStrategyCodes.value = [...codes];
  }

  /**
   * 拉一次诊断（可带策略 code）。**只采纳最后一次**：
   * 旧响应整段丢弃，连 `loading` 都不碰（否则旧响应会关掉新请求的 loading）。
   */
  async function fetchDiagnosis(codes?: string[]): Promise<void> {
    const mySeq = ++requestSeq;
    diagnosisLoading.value = true;
    try {
      const res = await getEngineDiagnosis(codes);
      if (mySeq !== requestSeq) return;
      diagnosis.value = res.data ?? null;
      diagnosisError.value = false;
    } catch (e) {
      if (mySeq === requestSeq) {
        console.error("加载策略诊断失败", e);
        diagnosisError.value = true;
      }
    } finally {
      if (mySeq === requestSeq) diagnosisLoading.value = false;
    }
  }

  /**
   * 首屏 / 页面刷新：三个端点一次并发，**只有一次**诊断请求。
   * 默认全选 = 不传 strategy；有深链焦点时只按焦点的策略请求（见口径 5）。
   * `strategies` 回来后回填选择，不触发第二次请求（PRD 6.2）。
   *
   * 用 `allSettled` 而不是 `all`：三份数据彼此独立，行为画像慢/失败是局部降级，
   * 不能一笔带过把整个诊断卡打成「加载失败」（2026-12-10 真库超时实测）。
   */
  async function loadDiagnosis() {
    const mySeq = ++requestSeq;
    diagnosisLoading.value = true;
    const requested = focusStrategy.value;
    const [strategyResult, diagnosisResult, behaviorResult] =
      await Promise.allSettled([
        getEngineStrategies(),
        getEngineDiagnosis(requested ? [requested] : undefined),
        getEngineBehavior()
      ]);
    if (mySeq !== requestSeq) return;

    if (strategyResult.status === "fulfilled") {
      strategies.value = strategyResult.value.data ?? [];
    } else {
      // 元信息只用于把 code 翻成人话；失败就原样显示 code，不阻断诊断
      console.error("加载策略列表失败", strategyResult.reason);
    }
    if (diagnosisResult.status === "fulfilled") {
      diagnosis.value = diagnosisResult.value.data ?? null;
      diagnosisError.value = false;
    } else {
      console.error("加载策略诊断失败", diagnosisResult.reason);
      diagnosisError.value = true;
    }
    if (behaviorResult.status === "fulfilled") {
      behavior.value = behaviorResult.value.data ?? null;
      behaviorError.value = false;
    } else {
      console.error("加载行为画像失败", behaviorResult.reason);
      behaviorError.value = true;
    }

    // 回填选择：有焦点策略就只选它（选择器必须与「这次请求实际用了什么」一致，
    // 否则页面显示「全选」却只有一条策略的信号，是另一种静默错口径）；
    // 无焦点时回填全选——只是让选择器显示成已选中，**不发请求**
    syncSelection(requested ? [requested] : allStrategyCodes());
    diagnosisLoading.value = false;
  }

  /**
   * 用户改了策略勾选（**只有用户交互才调这里**，程序回填走 `syncSelection`）。
   *
   * 清空勾选 ⇒ 不发请求，空态由 `visibleItems` 承担（见上面的口径 2）。
   */
  async function onStrategyChange(codes: string[]) {
    selectedStrategyCodes.value = [...codes];
    if (codes.length === 0) return;
    await fetchDiagnosis(codes);
  }

  /** 状态档切换：纯本地过滤，**不发请求**（PRD 6.3） */
  function onStatusChange(status: StatusFilter) {
    statusFilter.value = status;
  }

  /**
   * 重置筛选（P1-3）：状态回「全部」、策略回全选、深链焦点清空。
   *
   * 清焦点是 #3557 的配套：不清的话提示条与高亮会留在页面上，而筛选已经回到全量，
   * 用户看到的提示与实际筛选不一致。焦点只在首屏与重置时生效（口径 5）。
   *
   * 只有「原来不是全选」时才需要重新拉一次全量——否则为空操作，白打一次诊断
   * （它在真库上要读全持仓净值序列）。
   */
  function resetFilters() {
    const wasAll = isAllSelected();
    statusFilter.value = "all";
    if (focus) focus.value = null;
    const codes = allStrategyCodes();
    selectedStrategyCodes.value = codes.length ? codes : null;
    if (!wasAll && codes.length > 0) void fetchDiagnosis();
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
    behaviorError,
    selectedStrategyCodes,
    statusFilter,
    selectionEmpty,
    visibleItems,
    focusStrategy,
    highlightSymbol,
    loadDiagnosis,
    fetchDiagnosis,
    onStrategyChange,
    onStatusChange,
    resetFilters,
    syncSelection
  };
}
