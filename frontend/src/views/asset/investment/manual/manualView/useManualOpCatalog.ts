import { computed, ref, watch, type Ref } from "vue";
import {
  getAssetOperations,
  type AssetOperation,
  type LedgerTypeKey
} from "@/api/assetOperations";
import { opLayoutOf, type OpLayout } from "./manualEntryModel";

/**
 * 操作目录（M29/P3）：按当前账户的 `ledger_type` 向后端取手动操作集。
 *
 * 目录就是后端 `operation_specs` 的过滤视图（`GET /api/meta/asset-operations/?ledger_type=`），
 * 前端不再维护操作数组；本 composable 只负责**取 + 按账户组缓存 + 降级**。
 *
 * 降级口径（记账页不能被目录拉取失败搞崩）：
 * - 拿不到 → `operations` 为空、`layout` 为 null（切换栏不渲染单选组），`failed` 置真，
 *   由页面占位文案说明「加载失败」，**不**伪造成「没有操作可选」；
 * - 切账户组时**先清空旧目录**再请求：旧目录里的 `buy`/`sell` 对新账户组不成立，
 *   留着会在等待期间渲染出不属于该组的选项。
 */

/** `ledger_type` → 接口参数（bank 与 fund 共用一套操作，但请求仍带真实值，便于后端各自扩展） */
export function ledgerTypeKeyOf(
  ledgerType: string | null
): LedgerTypeKey | null {
  if (
    ledgerType === "stock" ||
    ledgerType === "fund" ||
    ledgerType === "bank"
  ) {
    return ledgerType;
  }
  return null;
}

/** 按账户组缓存的目录：切账户来回切不重复请求（失败不缓存，下次进组重试） */
const catalogCache = new Map<LedgerTypeKey, AssetOperation[]>();

export function useManualOpCatalog(deps: {
  currentLedgerType: Ref<string | null>;
}) {
  const operations = ref<AssetOperation[]>([]);
  const loading = ref(false);
  const failed = ref(false);
  /** 请求序号：切账户时丢弃在途的旧响应，避免慢响应覆盖新账户组的目录 */
  let seq = 0;

  const ledgerTypeKey = computed<LedgerTypeKey | null>(() =>
    ledgerTypeKeyOf(deps.currentLedgerType.value)
  );

  async function load(key: LedgerTypeKey | null) {
    const mine = ++seq;
    failed.value = false;
    if (!key) {
      operations.value = [];
      loading.value = false;
      return;
    }
    const cached = catalogCache.get(key);
    if (cached) {
      operations.value = cached;
      loading.value = false;
      return;
    }
    operations.value = [];
    loading.value = true;
    try {
      const res = await getAssetOperations({ ledger_type: key });
      const ops = res?.data?.operations ?? [];
      catalogCache.set(key, ops);
      if (mine === seq) operations.value = ops;
    } catch {
      if (mine === seq) {
        operations.value = [];
        failed.value = true;
      }
    } finally {
      if (mine === seq) loading.value = false;
    }
  }

  watch(ledgerTypeKey, key => void load(key), { immediate: true });

  /** 切换栏的主 / 副分组（后端 `manual=true` 且本页有表单可承接的项） */
  const layout = computed<OpLayout | null>(() =>
    opLayoutOf(deps.currentLedgerType.value, operations.value)
  );

  return { operations, loading, failed, layout };
}
