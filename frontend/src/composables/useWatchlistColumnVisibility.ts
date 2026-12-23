/**
 * 自选表格列显隐 + 顺序偏好（issue #993 / #992；跨设备同步 #1337 方案 B）
 *
 * 职责：维护「哪些列被用户隐藏」与「可拖拽列的自定义顺序」。
 * 双层持久化：本机 localforage（IndexedDB 优先，降级 localStorage）
 * + 云端 user_preferences（按 user_id 私有，换设备/换浏览器不丢）。
 *
 * 2026-12-15：本地 ↔ 云端同步流水线收口进共享骨架 `useSyncedPreference`
 * （时序契约：本地先行 + pickNewer 择新 + 单向收敛 + 用户动作才写盘），
 * 与快捷筛选 / 探市 banner / 指数条共用同一条通道，删除本文件内的手写副本。
 *
 * 设计要点：
 * - 模块级单例状态：自选页 index.vue 与 SettingsDrawer 共享同一份，
 *   抽屉内勾选即时反映到表格，无需事件往返；
 * - 只持久化「被隐藏的列 key」+「可拖拽列的顺序」，而非全量配置：
 *   新增列默认可见且落在默认位置，避免老用户升级后新列被旧缓存吃掉；
 * - 顺序只记录 draggable=true 的中段列：固定列（marker/product 左固定、
 *   actions 右固定）不参与拖拽，重建时按默认定义归位；
 * - 云端不可达/未登录一律静默回退本地（本地缓存永远兜底）。
 */
import { computed, type ComputedRef, type Ref } from "vue";
import { PREFERENCE_KEYS } from "@/api/preferenceKeys";
import { useSyncedPreference } from "@/composables/useSyncedPreference";
import type { ColumnSettings } from "@/composables/watchlistColumnPrefs";
import {
  watchlistColumnDefs,
  type ColumnDef,
  type ColumnGroup
} from "@/views/asset/watchlist/columnDefs";
// 列序重建算法（纯函数，含「部分顺序不可当全量用」的推导与回归判据）
import { rebuildColumnOrder } from "@/views/asset/watchlist/columnOrder";
// 品类视图统一表模板（#4022）：默认列集 / 列序 / 预留卡槽（只登记不渲染）
import {
  applyCategoryTemplateOrder,
  getCategoryTemplate,
  isInCategoryTemplate
} from "@/views/asset/watchlist/categoryViews";
// 分组口径（通用组按 group 归属收列，与 scope 无关）与判据都在该纯模块内
import { buildColumnGroups } from "@/views/asset/watchlist/columnGroups";

/** 本地缓存键（历史键原样保留；云端键见 api/preferenceKeys.ts 登记表） */
const STORAGE_KEY = "watchlist-column-settings";

/** 校验/归一化：hidden 非数组即整份视为无效（与旧 readLocal 的判据一致）；
 *  shown / order 缺省补空数组（旧缓存兼容），order 里的幽灵 key 由
 *  customOrder 计算属性收敛（定义删列后不产生幽灵顺序）。 */
function normalizeSettings(raw: unknown): ColumnSettings | null {
  if (
    !raw ||
    typeof raw !== "object" ||
    !Array.isArray((raw as ColumnSettings).hidden)
  ) {
    return null;
  }
  const r = raw as ColumnSettings;
  return {
    hidden: r.hidden,
    shown: Array.isArray(r.shown) ? r.shown : [],
    order: Array.isArray(r.order) ? r.order : []
  };
}

/**
 * 双层同步骨架（本地 localforage + 云端 user_preferences）：模块级单例，
 * 页面与抽屉共享同一份持久化状态。用户显式动作（勾选 / 拖拽 / 重置）才 save。
 * ⚠️ 骨架返回的 `value` 是 Ref：解构后用 `.value` 读 T（普通对象返回不自动解包）。
 */
const {
  value: syncedSettings,
  load: loadSynced,
  save: saveSynced
} = useSyncedPreference<ColumnSettings>({
  cloudKey: PREFERENCE_KEYS.WATCHLIST_COLUMN_SETTINGS,
  localKey: STORAGE_KEY,
  normalize: normalizeSettings,
  defaultValue: { hidden: [], shown: [], order: [] }
});

/** 用户显式隐藏的列 key 集合（派生自持久化状态，只读） */
const hiddenKeys = computed(() => new Set(syncedSettings.value.hidden));
/** 默认隐藏、但被用户显式开启过的列（#993 新增列的默认关闭语义） */
const shownKeys = computed(() => new Set(syncedSettings.value.shown));
/** 可拖拽列的自定义顺序：只保留仍存在于当前定义中的 key（幽灵顺序自愈） */
const customOrder = computed(() => {
  const known = new Set(
    watchlistColumnDefs.filter(d => d.draggable).map(d => d.key)
  );
  return syncedSettings.value.order.filter(k => known.has(k));
});

/** 用户动作的唯一写入口：基于当前持久化状态合成下一份设置并三写 */
function persistSettings(patch: Partial<ColumnSettings>): void {
  saveSynced({
    hidden: patch.hidden ?? syncedSettings.value.hidden,
    shown: patch.shown ?? syncedSettings.value.shown,
    order: patch.order ?? syncedSettings.value.order
  });
}

export interface WatchlistColumnVisibility {
  /** 可被用户隐藏的列（hideable=true），供设置面板渲染勾选项 */
  hideableColumns: ComputedRef<ColumnDef[]>;
  /**
   * 按品类分组的可隐藏列（2026-09-12）：分组仅影响设置面板的呈现组织，
   * 不改变显隐判定（仍走 isHidden/toggleColumn）。空分组自动剔除。
   */
  groupedHideableColumns: ComputedRef<
    { key: ColumnGroup; title: string; desc: string; cols: ColumnDef[] }[]
  >;
  /** 实际参与表格渲染的列：按自定义顺序排列，再过滤掉被隐藏的列 */
  visibleColumns: ComputedRef<ColumnDef[]>;
  isHidden: (key: string) => boolean;
  toggleColumn: (key: string, visible: boolean) => void;
  resetColumns: () => void;
  /** 表头拖拽结束：提交可拖拽列的新顺序（#992） */
  applyOrder: (orderedKeys: string[]) => void;
}

export function useWatchlistColumnVisibility(
  activeCategory?: Ref<string | null> | ComputedRef<string | null>
): WatchlistColumnVisibility {
  // 首次 use 才启动同步（与旧实现的 loadStarted 懒加载语义一致，单例 load 幂等）
  void loadSynced();

  /** 当前「品类」：类型筛选命中单一品类时为其 asset_type；否则 null＝混合视图（#1285） */
  const activeCat = computed(() => activeCategory?.value ?? null);

  /**
   * 视图作用域可见性（不含用户显隐偏好）。两个维度各管一段，互不越权：
   * - **混合视图**（`cat == null`）：看 `scope` —— 只有 `scope:"mixed"` 的通用列出现；
   * - **品类视图**（命中单一品类）：看 `appliesTo` —— 该列对当前品类成立（缺省＝全品类）即出现，
   *   与 `scope` 无关。`scope` 只回答「混合视图要不要出现」，不回答「品类视图要不要出现」。
   *
   * 历史坑（#1425 用户实测）：原实现把 `if (def.scope === "mixed") return true;` 短路在最前，
   * 于是「最新价 / 涨跌幅 / 持有数量 / 持仓市值 / 持仓收益」这些 `scope:"mixed"` 的列，
   * 在**基金经理、投顾组合**这类无行情、无持仓语义的品类视图里也照常出现
   * （选「基金经理」看到的表头却是最新价 / 涨跌幅 / 持有数量）。
   * 现改为品类视图一律由 `appliesTo` 把关，配合 columnDefs 的
   * `QUOTE_TYPES`（有行情）与 `TRADABLE_TYPES`（可交易）收敛适用范围。
   */
  function isVisibleInView(def: ColumnDef): boolean {
    const cat = activeCat.value;
    if (!cat) return def.scope === "mixed";
    // 品类视图：先过 appliesTo，再过品类模板（#4022）——模板存在时只有模板列为默认可见；
    // 未知品类没有模板，回退到旧的 appliesTo 口径。
    if (def.appliesTo && !def.appliesTo.includes(cat)) return false;
    if (!getCategoryTemplate(cat)) return true;
    return isInCategoryTemplate(cat, def.key);
  }

  /**
   * 「无用户显隐偏好时」当前视图是否默认可见（#4022）。
   *
   * 与旧逻辑的唯一差异：品类模板中的列**不受 `defaultHidden` 束缚**——投顾组合的
   * `return_*` 等列在混合视图仍默认隐藏，但在 `portfolio` 品类模板中默认可见。
   * `toggleColumn` 据此判断是否需要写入 `shown`（避免把默认可见列误记成显式开启）。
   */
  function isVisibleByDefault(def: ColumnDef): boolean {
    if (!isVisibleInView(def)) return false;
    const cat = activeCat.value;
    if (def.defaultHidden && !(cat && isInCategoryTemplate(cat, def.key))) {
      return false;
    }
    return true;
  }

  const hideableColumns = computed(() =>
    watchlistColumnDefs.filter(d => d.hideable)
  );

  /**
   * 按「品类视图」分组（设置面板「表格列显示」分导航渲染，2026-09-12 修订）：
   * 每个非「通用」视图 = 通用列 + 该品类专属列合并呈现，让用户在「基金」视图下
   * 一屏配齐基金相关的所有列，不必跨两个分组跳。通用列因同一 key 共享，跨视图显隐
   * 状态天然同步；UI 以配色区分「通用/专属」。无列的组剔除，避免空标题。
   *
   * ⚠️ 通用列**只能按 `COLUMN_GROUP_MAP` 的归类取**，不能按 `scope === "mixed"` 取：
   * 后者会让 scope=category 但语义属通用的列（#2650 的 `trend`）在设置面板里消失。
   * 口径与回归判据见 `views/asset/watchlist/columnGroups.ts` 与其单测。
   */
  const groupedHideableColumns = computed(() =>
    buildColumnGroups(hideableColumns.value)
  );

  /**
   * 全量列按自定义顺序重排：非拖拽列（固定列/内置列）保持默认锚点位置，
   * 拖拽列按保存顺序依次填入原拖拽区槽位——固定列左右包夹的布局不被破坏。
   *
   * ⚠️ 重建算法必须由 `rebuildColumnOrder` 负责（2026-10-30）：持久化的 `order`
   * 只含「当时可见」的列（7~8 个），而可拖拽槽位约 50 个。曾在此就地实现「按槽位
   * shift、队列空则保留原位」，于是同一列既占了别人的槽位、又留在自己的原生槽位，
   * 表头整段重复（走势/持有数量/持仓市值/持仓收益 各两遍）。详见 columnOrder.ts。
   */
  const orderedColumns = computed(() =>
    rebuildColumnOrder(
      applyCategoryTemplateOrder(watchlistColumnDefs, activeCat.value),
      customOrder.value
    )
  );

  /**
   * 实际渲染的列 = 自定义顺序 × 用户显隐偏好 × **视图作用域**（#1285）：
   * - 固定/内置列恒显示；
   * - 用户显式关闭（hiddenKeys）→ 隐藏；
   * - 用户显式开启（shownKeys）→ **任何视图都显示**（覆盖视图作用域与默认隐藏）；
   * - 默认隐藏且未开启 → 隐藏；
   * - 其余按视图作用域：混合视图只显示 `scope:"mixed"` 通用列；
   *   品类视图显示该品类命中 `appliesTo` 的列。
   */
  const visibleColumns = computed(() =>
    orderedColumns.value.filter(d => {
      if (!d.hideable) return true;
      if (hiddenKeys.value.has(d.key)) return false;
      if (shownKeys.value.has(d.key)) return true;
      return isVisibleByDefault(d);
    })
  );

  /**
   * 返回「当前视图下是否实际隐藏」，而非「用户是否显式隐藏过」。
   * SettingsDrawer 以 `!isHidden(key)` 作为勾选框的 model-value：
   * - 默认隐藏列 / 当前视图不含的品类专属列，都会显示为「未勾选」，与表格所见一致；
   * - 勾上即「显式开启」→ 任何视图都显示（`toggleColumn` 对称）。
   * hiddenCount 统计同样依赖本语义。
   */
  function isHidden(key: string): boolean {
    const def = watchlistColumnDefs.find(d => d.key === key);
    // 不可隐藏列恒为可见：即便历史残留 hiddenKeys 含该 key，也不应显示「已隐藏」矛盾态
    if (def && !def.hideable) return false;
    return !visibleColumns.value.some(d => d.key === key);
  }

  function toggleColumn(key: string, visible: boolean): void {
    const def = watchlistColumnDefs.find(d => d.key === key);
    // 不可隐藏列（固定列/内置列）恒可见：即便被错误调用也不写入持久化数据，避免污染
    if (!def || !def.hideable) return;
    const nextHidden = new Set(hiddenKeys.value);
    const nextShown = new Set(shownKeys.value);
    if (visible) {
      nextHidden.delete(key);
      // 显式开启：仅当「无用户偏好时该列仍不可见」（默认隐藏 / 当前视图不含它）才记入 shown，
      // 否则记入只是污染持久化数据。shown 语义 = 任何视图都显示。
      if (!isVisibleByDefault(def)) nextShown.add(key);
      else nextShown.delete(key);
    } else {
      nextHidden.add(key);
      nextShown.delete(key);
    }
    persistSettings({ hidden: [...nextHidden], shown: [...nextShown] });
  }

  function resetColumns(): void {
    // 恢复默认：清空显隐与顺序记录（默认隐藏列回到隐藏态，顺序回默认定义）
    persistSettings({ hidden: [], shown: [], order: [] });
  }

  function applyOrder(orderedKeys: string[]): void {
    persistSettings({ order: [...orderedKeys] });
  }

  return {
    hideableColumns,
    groupedHideableColumns,
    visibleColumns,
    isHidden,
    toggleColumn,
    resetColumns,
    applyOrder
  };
}
