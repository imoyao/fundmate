import { computed, nextTick, onMounted, ref, watch } from "vue";
import { useRoute, useRouter, type LocationQuery } from "vue-router";
import type { DanglingRefGroup, DiscrepancyItem } from "@/api/reconciliation";
import { normalizeDomain } from "../utils/domainQuery";
import {
  decodeWorkbenchQuery,
  encodeWorkbenchQuery,
  sameWorkbenchQuery
} from "../utils/workbenchQuery";
import type { WorkbenchDomainKey } from "../constants/domainTabs";
import type { DanglingStage } from "../utils/danglingRefEnrichScope";
import type { ReconDetailContext } from "../utils/reconDetail";
import type { useWorkbenchDomains } from "./useWorkbenchDomains";
import type { useReconQueue } from "./useReconQueue";

/**
 * 页面动作编排：处理区上下文、弹窗状态、入站寻址、批量回补后的刷新。
 *
 * 从 index.vue 拆出，是为了守住 `scripts/check_vue_size.mjs` 的 406 行基线——
 * 页面壳只负责「摆组件 + 传值」，动作与状态各归其位（抽象克制，不引入回调注入）。
 */
export function useWorkbenchActions(
  domains: ReturnType<typeof useWorkbenchDomains>,
  queue: ReturnType<typeof useReconQueue>
) {
  const router = useRouter();
  const route = useRoute();

  /** 元素类型从 useReconQueue 的 items 取（那里 ReconQueueItem 解析正常），
   *  不走本文件直接 import —— 后者的 import.row 字面量在 vue-tsc 下偶发解析成 unknown。 */
  type QueueItem = (typeof queue.items.value)[number];

  /** 既有域面板继续承载真实写路径与二次确认，这里只做只读快照的组装 */
  const detailContext = computed<ReconDetailContext>(() => ({
    bDiscs: domains.bDiscs.value,
    cDiscs: domains.cDiscs.value,
    loading: domains.loading.value,
    eItems: domains.eItems.value,
    eLoading: domains.eLoading.value,
    eActing: domains.eActing.value,
    ghostGroups: domains.ghostGroups.value,
    ghostIgnored: domains.ghostIgnored.value,
    ghostLoading: domains.ghostLoading.value,
    ghostDeletingId: domains.ghostDeletingId.value,
    ghostUndoingId: domains.ghostUndoingId.value,
    taxItems: domains.taxItems.value,
    taxTotalCents: domains.taxTotalCents.value,
    taxPendingCount: domains.taxPendingCount.value,
    taxDeferredCount: domains.taxDeferredCount.value,
    taxExemptCount: domains.taxExemptCount.value,
    taxLoading: domains.taxLoading.value,
    danglingRefs: domains.danglingRefs.value,
    danglingLoading: domains.danglingLoading.value,
    orphanLedgers: domains.orphanLedgers.value,
    orphanLoading: domains.orphanLoading.value,
    errors: domains.loadErrors.value,
    // 快照态（#3963）：抽屉据此收起写入口，只留只读的来龙去脉
    writesBlocked: domains.writesBlocked.value
  }));

  const activeDetailId = ref<string | null>(null);
  /** 与 item 解耦：入站寻址即使该类一条待办都没有，也要能看到空态处理区 */
  const activeDomain = ref<WorkbenchDomainKey | null>(null);
  /**
   * 域 F 的当前阶段（漏斗，2026-11-13）：阶段聚合项点开的是「阶段面板」，
   * 只列该阶段的组，动作在执行区。非 null 蕴含 activeDomain === "F"。
   */
  const activeStage = ref<DanglingStage | null>(null);
  const activeItem = computed(
    () => queue.items.value.find(i => i.id === activeDetailId.value) ?? null
  );

  const supplementVisible = ref(false);
  const supplementTarget = ref<DiscrepancyItem | null>(null);
  const danglingFixVisible = ref(false);
  const danglingFixGroup = ref<DanglingRefGroup | null>(null);
  const batchVisible = ref(false);
  /** 批量弹窗的数据源：确认处理全部 ready 项，或单条孤儿也走 ReconBatchDialog，
   *  避免两套入口。用 computed 暴露，与 useReconQueue 的 allReadyItems 同形。 */
  const batchSource = ref<QueueItem[]>([]);
  const batchItems = computed<QueueItem[]>(() => batchSource.value);

  function openSupplement(row: DiscrepancyItem): void {
    // 快照态闸门：补录 / 修正会写流水与持仓，快照里的数据可能已过期
    if (domains.guardWrite()) return;
    supplementTarget.value = row;
    supplementVisible.value = true;
  }

  function openDanglingFix(group: DanglingRefGroup): void {
    if (domains.guardWrite()) return;
    danglingFixGroup.value = group;
    danglingFixVisible.value = true;
  }

  function goTo(to: string | { name: string }): void {
    void router.push(to);
  }

  /** 处理区改成右侧抽屉：选中一条只切换抽屉内容，队列不位移、滚动位置不变 */
  const detailOpen = computed(
    () => activeDetailId.value !== null || activeDomain.value !== null
  );

  /** 点队列卡：开抽屉，不切视图、不重挂载、不滚动页面；选中项只写地址栏（#3866） */
  function openItem(item: QueueItem): void {
    // 域 F 的阶段聚合项（漏斗，2026-11-13）：点开的是阶段面板，不是单条
    // 执行区——聚合项没有单一载荷，落进单条视图动作只会作用于 groups[0]。
    if (item.payload.kind === "danglingStage") {
      openStage(item.payload.stage);
      return;
    }
    activeDomain.value = item.sourceDomain;
    activeDetailId.value = item.id;
    // 单条聚焦不是阶段面板：换条目时把上一阶段的面板退掉，两个视图不叠加
    activeStage.value = null;
  }

  /**
   * 点域 F 的阶段聚合项（payload.kind === "danglingStage"）：开域 F 的阶段
   * 面板，只列该阶段的组。面板只导航不做写操作（漏斗：动作唯一入口在执行区）。
   */
  function openStage(stage: DanglingStage): void {
    activeDomain.value = "F";
    activeStage.value = stage;
    activeDetailId.value = null;
  }

  /** 翻页后把队列头带回视野，避免用户停在上一段的末尾 */
  function scrollQueueTop(): void {
    scrollTo(".recon-queue");
  }

  function closeDetail(): void {
    activeDomain.value = null;
    activeDetailId.value = null;
    activeStage.value = null;
  }

  /** 确认处理：全量处理所有 ready 项（不勾选子集） */
  function openBatchAll(): void {
    // 批量确认会一次性落账：拿过期快照批量提交是这张卡最重的风险，必须先刷完
    if (domains.guardWrite()) return;
    if (queue.allReadyItems.value.length === 0) return;
    batchSource.value = queue.allReadyItems.value;
    batchVisible.value = true;
  }

  /** 抽屉里单条孤儿「核对并归入账本」：复用同一枚 ReconBatchDialog，只传这一条 */
  function openOrphanFix(item: QueueItem): void {
    if (domains.guardWrite()) return;
    batchSource.value = [item];
    batchVisible.value = true;
  }

  async function onBatchSubmitted(): Promise<void> {
    try {
      await Promise.all([domains.reload("dangling"), domains.reload("orphan")]);
    } finally {
      batchVisible.value = false;
    }
  }

  function scrollTo(selector: string): void {
    nextTick(() => {
      document
        .querySelector(selector)
        ?.scrollIntoView({ behavior: "smooth", block: "start" });
    });
  }

  /**
   * `?domain=A…G` 入站寻址：落到对应任务并展开该类处理区（总览面板）。
   * 域只用于寻址与「来源」标签，不重新变成导航维度。
   * 入站只展开「域面板」总览、不自动选中某一条——抽屉 ③ 在选中具体待办时才换成
   * 单条聚焦动作（ReconItemAction），避免 `?domain=` 直达也掉进单条视图、把面板 e2e 覆盖打掉。
   * 首屏数据未回来时 items 为空，故用 pendingDomain 等队列就绪再定位域。
   */
  const pendingDomain = ref<WorkbenchDomainKey | null>(
    normalizeDomain(route.query.domain) ?? null
  );

  /* ────────────── 选中项 / 筛选持久化（#3866） ────────────── */

  /**
   * setup 阶段同步读一次 query（不用 onMounted）：深链进来先按默认筛选渲染一遍再
   * 切回存档筛选，用户会看到列表闪一次。
   *
   * 写地址栏只走 `history.replaceState`（见 `utils/workbenchQuery` 顶部注释）——
   * 走 `router.replace` 会撞 #2706：布局层 `:key="fullPath"` 会让整页重建、重跑
   * 全部 loader。代价是 `route.query` 不跟着变，故读取只此一次，别改成双向 watch。
   */
  const restored = decodeWorkbenchQuery(route.query);
  const savedFilter = restored.filter;
  const hasSavedFilter =
    savedFilter.keyword !== queue.filter.value.keyword ||
    savedFilter.task !== queue.filter.value.task ||
    savedFilter.segment !== queue.filter.value.segment ||
    savedFilter.batchId !== queue.filter.value.batchId;
  if (hasSavedFilter) queue.filter.value = savedFilter;
  /** 存档筛选只在 `?domain=` 定位之后补写一次（补完即清，别把用户后续的改动顶掉） */
  let savedFilterPending = hasSavedFilter;

  /** 待恢复的选中项 / 阶段：首屏数据未回时队列是空的，等 items 就绪再定位 */
  const pendingItem = ref<string | null>(restored.item);
  const pendingStage = ref<DanglingStage | null>(restored.stage);

  /** 地址栏 query 的本地镜像：`route.query` 在 replaceState 之后不再更新 */
  let baseline: LocationQuery = { ...route.query };

  function writeUrl(): void {
    if (typeof history === "undefined" || !history.replaceState) return;
    const next = encodeWorkbenchQuery(
      {
        filter: queue.filter.value,
        item: activeDetailId.value,
        stage: activeStage.value
      },
      baseline
    );
    if (sameWorkbenchQuery(baseline, next)) return;
    const resolved = router.resolve({ path: route.path, query: next }).href;
    const hashMode =
      typeof window !== "undefined" && window.location.hash.startsWith("#/");
    history.replaceState(
      history.state,
      "",
      hashMode && !resolved.startsWith("#") ? `#${resolved}` : resolved
    );
    baseline = next;
  }

  watch([queue.filter, activeDetailId, activeStage], () => writeUrl(), {
    deep: true
  });

  /**
   * 把「待定位」的三样东西落到真实状态上：入站域 → 存档筛选 → 选中项 / 阶段。
   *
   * 顺序有意义：`focusDomain` 会把筛选重置成「默认 + 该域任务」，所以存档筛选
   * 必须在它之后写回；存档的选中项（`?item=`）又优先于域总览（那只是兜底落地）。
   * 队列还没数据时（首屏 loader 未回）什么都不做，等 `queue.items` 触发。
   */
  function applyPendingLocation(): void {
    if (queue.items.value.length === 0) return;
    if (pendingDomain.value) {
      const domain = pendingDomain.value;
      pendingDomain.value = null;
      activeDomain.value = domain;
      activeStage.value = null;
      queue.focusDomain(domain);
      if (savedFilterPending) queue.filter.value = savedFilter;
    }
    if (pendingStage.value) {
      const stage = pendingStage.value;
      pendingStage.value = null;
      activeDomain.value = "F";
      activeStage.value = stage;
      activeDetailId.value = null;
    }
    savedFilterPending = false;
    if (pendingItem.value) {
      const id = pendingItem.value;
      pendingItem.value = null;
      const found = queue.items.value.find(i => i.id === id);
      if (found) {
        activeDomain.value = found.sourceDomain;
        activeDetailId.value = found.id;
        activeStage.value = null;
      }
    }
  }

  /** 队列就绪即落地一次；晚到的 `?domain=`（页内横幅跳转）由下面的 route watcher 触发 */
  watch(queue.items, applyPendingLocation, { immediate: true });

  watch(
    () => route.query.domain,
    raw => {
      const next = normalizeDomain(raw);
      if (!next) return;
      pendingDomain.value = next;
      pendingStage.value = null;
      pendingItem.value = null;
      applyPendingLocation();
    }
  );

  onMounted(() => {
    // 2026-12-08：`?recognize=1` 入站直达已撤销——AI 识别统一由导入向导 Step 1 承载，
    // 对账中心不再有 AI 弹窗，「记一笔」抽屉也改为跳导入向导。
    void domains.loadAll();
  });

  return {
    detailContext,
    detailOpen,
    activeDetailId,
    activeDomain,
    activeStage,
    activeItem,
    supplementVisible,
    supplementTarget,
    danglingFixVisible,
    danglingFixGroup,
    batchVisible,
    openSupplement,
    openDanglingFix,
    goTo,
    openItem,
    openStage,
    closeDetail,
    scrollQueueTop,
    openBatchAll,
    onBatchSubmitted,
    openOrphanFix,
    batchItems
  };
}
