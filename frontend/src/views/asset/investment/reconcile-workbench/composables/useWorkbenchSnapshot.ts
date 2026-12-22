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

/** 键前缀：改结构必须同时改 `version` 与这里的 `v1`，否则旧快照会被当新结构读 */
const KEY_PREFIX = "recon-snapshot:v1";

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
  const store = localForage();

  async function cacheKey(): Promise<string | null> {
    const familyId = await resolveFamilyId();
    return familyId == null ? null : `${KEY_PREFIX}:${familyId}`;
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
      await store.setItem(key, payload, TTL_MINUTES);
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
      const value = (await store.getItem(key)) as unknown;
      if (
        !value ||
        typeof value !== "object" ||
        (value as WorkbenchSnapshotPayload).version !== SCHEMA_VERSION ||
        typeof (value as WorkbenchSnapshotPayload).data !== "object" ||
        (value as WorkbenchSnapshotPayload).data === null
      ) {
        await store.removeItem(key);
        return null;
      }
      return value as WorkbenchSnapshotPayload;
    } catch {
      return null;
    }
  }

  /** 清掉本家庭的快照（登出用） */
  async function clear(): Promise<void> {
    const key = await cacheKey();
    if (!key) return;
    try {
      await store.removeItem(key);
    } catch {
      /* 清不掉不影响正确性：键按家庭隔离，换号读不到 */
    }
  }

  return { save, load, clear };
}
