/**
 * 对账中心首屏快照缓存（#3963）。
 *
 * ## 为什么要有这一层
 *
 * 进对账中心原先必然整屏「正在检查账上记录…」：`loadAll` 串着 freshness 与 10 个
 * loader，慢网下像卡死，用户以为每次都在重算。快照让首屏先渲染上一次的结果，
 * 后台静默刷新完再替换——数据是同一批、只是先到一步。
 *
 * ## 为什么用 IndexedDB（`@/utils/localforage`）而不是 localStorage
 *
 * 缓存体是 10 个域的**原始行**：脏账本上 `danglingRefs` / `orphanLedgers` 动辄几百条，
 * 整个快照可能到 MB 级。localStorage 只有 5MB 且同步写会卡主线程；localforage 首选
 * IndexedDB、不支持时自动降级，正好覆盖这两种设备。
 *
 * ## 边界（都不做降级猜测，只做「有就是有，没有当没有」）
 *
 * - **按 family 分键**：`familyId` 拿不到就既不读也不写——同一台设备上换账号登录时，
 *   拿别人的快照当自己的首屏比「转圈」危险得多。
 * - **版本不符即丢弃**：接口字段改过之后旧快照反序列化能过、语义已错，
 *   `version` 一变就清掉，不试着重映射。
 * - **写失败一律静默**：缓存是加速层，它挂了页面必须照常工作。
 * - **超大不写**：超过 `MAX_BYTES` 直接放弃，避免把 IndexedDB 塞满。
 */
import { localForage } from "@/utils/localforage";
import type {
  DanglingRefList,
  DiscrepancyItem,
  DividendEvidenceItem,
  DividendTaxPendingItem,
  GhostDuplicateGroupItem,
  GhostDuplicateIgnore,
  OrphanLedgerList,
  ShareIntegrityItem
} from "@/api/reconciliation";
import type { ReconciliationItem } from "@/api/eaccount";

/** 键前缀：改结构必须同时改 `version` 与这里的 `v1`，否则旧快照会被当新结构读。
 *  导出是为了登出清理能按前缀扫（那时已经解析不出 familyId 了）。 */
export const WORKBENCH_SNAPSHOT_PREFIX = "recon-snapshot:v1";

/**
 * 超过这个年龄的快照不再允许写操作（#3963 复核）。
 *
 * 判据是**数据年龄**，不是「是否来自快照」：来自快照只说明这轮还没刷完，
 * 不能说明它旧。真正危险的是「刷新失败 + 手里还是几小时前的数据」。
 * 30 分钟是「刚离开又回来」与「隔了半天」之间的粗分界——对账台的写不可逆，
 * 宁可多拦一会儿（旁边就是重试按钮），也不拿半天前的队列去批量落账。
 */
export const SNAPSHOT_STALE_MS = 30 * 60 * 1000;

/** 24 小时。对账是「用户主动来干活」的场景，跨天再拿昨天的队列当首屏只会误导 */
const TTL_MINUTES = 24 * 60;

/** 单份快照上限：超过就不写（宁可首屏慢，也不要把存储塞爆） */
const MAX_BYTES = 1.5 * 1024 * 1024;

/** 与 `WorkbenchSnapshotPayload.version` 对应；读到别的值一律丢弃 */
const SCHEMA_VERSION = 1;

export interface WorkbenchSnapshotData {
  discs: DiscrepancyItem[];
  eItems: ReconciliationItem[];
  ghostGroups: GhostDuplicateGroupItem[];
  ghostIgnored: GhostDuplicateIgnore[];
  taxItems: DividendTaxPendingItem[];
  taxTotals: {
    totalCents: number;
    pendingCount: number;
    deferredCount: number;
    exemptCount: number;
  };
  danglingRefs: DanglingRefList | null;
  orphanLedgers: OrphanLedgerList | null;
  shareItems: ShareIntegrityItem[];
  dividendEvidenceItems: DividendEvidenceItem[];
  pendingDraftCount: number;
}

export interface WorkbenchSnapshotPayload {
  version: number;
  savedAt: number;
  data: WorkbenchSnapshotData;
}

/** 本 composable 调用内的缓存：一次挂载只解析一次家庭归属 */
let resolvedFamilyId: number | null | undefined;

async function resolveFamilyId(): Promise<number | null> {
  if (resolvedFamilyId !== undefined) return resolvedFamilyId;
  try {
    // 动态引入：缓存层是纯本地设施，不该把 auth → http → router → supabase 整条链
    // 静态拉进每个使用者的模块图（那会让任何引入本 composable 的单测都必须先造 supabase 环境）
    const { getMe } = await import("@/api/auth");
    const res = await getMe();
    resolvedFamilyId = res.data?.family?.id ?? null;
  } catch {
    resolvedFamilyId = null;
  }
  return resolvedFamilyId;
}

/** 重置家庭归属缓存（登出 / 切号后调用，避免把上一账号的键继续用下去） */
export function resetSnapshotIdentity(): void {
  resolvedFamilyId = undefined;
}

export function useWorkbenchSnapshot() {
  /**
   * 存储实例**懒建**：`localForage()` 一构造就会 `config({ driver: [...] })`，
   * 在没有 IndexedDB / localStorage 的环境里那条 promise 会 reject 成未捕获异常。
   * 仅仅 `useWorkbenchDomains()`（很多单测如此）不该因此炸掉——它可能一次缓存都不碰。
   */
  let storeRef: ReturnType<typeof localForage> | null = null;
  const store = () => (storeRef ??= localForage());

  async function cacheKey(): Promise<string | null> {
    const familyId = await resolveFamilyId();
    return familyId == null ? null : `${WORKBENCH_SNAPSHOT_PREFIX}:${familyId}`;
  }

  /**
   * 写入快照。返回是否真的写进去了——页面不关心结果，但单测需要能区分
   * 「没写」与「写了」，「静默失败」与「成功」在代码里必须可分辨。
   */
  async function save(data: WorkbenchSnapshotData): Promise<boolean> {
    const key = await cacheKey();
    if (!key) return false;
    try {
      const payload: WorkbenchSnapshotPayload = {
        version: SCHEMA_VERSION,
        savedAt: Date.now(),
        data
      };
      // 体积先过一遍再落盘：超大对象写进 IndexedDB 不会报错，
      // 但会把后续写入一起拖慢，且下次读取同样慢。
      if (JSON.stringify(payload).length > MAX_BYTES) return false;
      await store().setItem(key, payload, TTL_MINUTES);
      return true;
    } catch {
      return false;
    }
  }

  /** 读取快照。任何异常 / 版本不符 / 结构不像快照 ⇒ 返回 null（并清掉坏数据） */
  async function load(): Promise<WorkbenchSnapshotPayload | null> {
    const key = await cacheKey();
    if (!key) return null;
    try {
      const value = (await store().getItem(key)) as unknown;
      if (
        !value ||
        typeof value !== "object" ||
        (value as WorkbenchSnapshotPayload).version !== SCHEMA_VERSION ||
        typeof (value as WorkbenchSnapshotPayload).data !== "object" ||
        (value as WorkbenchSnapshotPayload).data === null
      ) {
        await store().removeItem(key);
        return null;
      }
      return value as WorkbenchSnapshotPayload;
    } catch {
      return null;
    }
  }

  /** 清掉当前家庭的快照 */
  async function clear(): Promise<void> {
    const key = await cacheKey();
    if (!key) return;
    try {
      await store().removeItem(key);
    } catch {
      /* 清不掉不影响正确性：键按家庭隔离，换号读不到 */
    }
  }

  /**
   * 按**前缀**清掉所有家庭的快照（登出用）。
   *
   * 刻意不复用 `clear()`：登出时 Supabase 会话已经失效，`getMe()` 拿不到
   * familyId，`clear()` 会在「没有键」那一支静默返回——看起来清了、实际没清。
   * 前缀扫描不依赖身份，且天然幂等（多个登出路径都会触发）。
   */
  async function clearAll(): Promise<void> {
    try {
      const keys = await store().keys();
      await Promise.all(
        keys
          .filter(k => k.startsWith(WORKBENCH_SNAPSHOT_PREFIX))
          .map(k => store().removeItem(k))
      );
    } catch {
      /* 存储整体不可用时也没有残留可清 */
    }
  }

  return { save, load, clear, clearAll };
}

/** 登出清理入口：给登录态模块直接调（不依赖 vue，也不依赖 familyId） */
export async function purgeWorkbenchSnapshots(): Promise<void> {
  await useWorkbenchSnapshot().clearAll();
}

/**
 * 快照时间的展示串（本地时区 `MM-DD HH:mm`）。
 *
 * 只服务「这是旧数据」的提示：缺失 / 非法一律返回空串，调用方据此不渲染，
 * 不用 `—` 之类占位冒充「有时间」。
 */
export function formatSnapshotTime(savedAt: number | null | undefined): string {
  if (!savedAt || !Number.isFinite(savedAt)) return "";
  const d = new Date(savedAt);
  if (Number.isNaN(d.getTime())) return "";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(
    d.getMinutes()
  )}`;
}
