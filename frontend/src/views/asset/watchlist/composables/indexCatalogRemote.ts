// frontend/src/views/asset/watchlist/composables/indexCatalogRemote.ts
/**
 * 指数条候选池的**运行时目录**（#3854）：内置 26 条 + 后端名录 `index_catalog`。
 *
 * ## 为什么是「内置 + 远端」而不是「全量远端」
 *
 * 内置 26 条是**逐条实测过行情码**的（腾讯码 / 东财 secid，见 indexCatalog.ts 头部），
 * 远端名录 4.2k 条里多数给不出实时码。若整盘换成远端：
 * - 现有用户已选中的 key（`sh000300` 这类小写腾讯码）会全部失配，顶栏直接空掉；
 * - 拿不到码的条目会把「能显示行情」的那批一起降级。
 *
 * 故：**内置优先、远端正向追加**；同一条指数（detailSymbol 相同）以内置为准，
 * 不覆盖已实测的码。
 *
 * ## key 的约定
 *
 * 内置 key 是腾讯码小写（`sh000300` / `hkHSI` / `usIXIC`），远端新增条目统一用
 * `symbol.toLowerCase()`（`csi930950` / `hkhsi` / `881001`）。key 是持久化主键，
 * **一旦发布不可再改**——改了等于把用户的配置清空。
 */
import { computed, ref } from "vue";
import type { IndexCatalogItem } from "@/api/products/indices";
import {
  INDEX_CATALOG,
  type IndexCatalogEntry,
  type IndexMarketGroup
} from "@/views/asset/watchlist/composables/indexCatalog";

/** 远端拉到的条目（key = 目录 key，与内置同 key 时以后者为准） */
const remoteEntries = ref<IndexCatalogEntry[]>([]);

/** 名录里的 exchange → 展示分组（境外非美市场统一归「全球」） */
function groupOf(exchange: string): IndexMarketGroup {
  const ex = exchange.toUpperCase();
  if (ex === "HK") return "HK";
  if (ex === "US") return "US";
  if (!ex || ex === "SH" || ex === "SZ" || ex === "CSI" || ex === "CNI")
    return "CN";
  return "GLOBAL";
}

function toEntry(item: IndexCatalogItem, key: string): IndexCatalogEntry {
  return {
    key,
    name: item.name,
    // 后端给不出码就是空串：前端不自己拼码（拼错只会去查一个不存在的行情）
    tencentCode: item.quote?.tencent_code ?? "",
    secid: item.quote?.em_secid ?? "",
    detailSymbol: item.symbol,
    group: groupOf(item.exchange),
    // 没有腾讯码就没有行情（东财 secid 只喂分时，不喂点位），按「不可靠」降级
    intradayReliable: Boolean(item.quote?.tencent_code)
  };
}

/** 全部可选条目：内置在前，远端追加 */
export const indexCatalogAll = computed<IndexCatalogEntry[]>(() => [
  ...INDEX_CATALOG,
  ...remoteEntries.value
]);

/** key → 条目（内置 + 远端） */
export const indexCatalogByKey = computed<Record<string, IndexCatalogEntry>>(
  () => Object.fromEntries(indexCatalogAll.value.map(e => [e.key, e]))
);

/** 仅保留目录中存在的 key（过滤持久化脏数据） */
export function filterValidKeys(keys: string[]): string[] {
  const byKey = indexCatalogByKey.value;
  return keys.filter(k => byKey[k]);
}

/** 目录 key：内置条目按 detailSymbol 复用其 key，其余用 `symbol.toLowerCase()` */
export function keyForItem(item: IndexCatalogItem): string {
  const detail = (item.symbol || "").toUpperCase();
  const builtin = INDEX_CATALOG.find(
    e => e.detailSymbol.toUpperCase() === detail
  );
  return builtin ? builtin.key : (item.symbol || "").toLowerCase();
}

/**
 * 把后端名录条目并入候选池。
 *
 * 与内置条目**同一条指数**（`detailSymbol` 相同，忽略大小写）时跳过：内置那条的行情码
 * 是实测过的，远端只保证「有名字」，覆盖会把可用行情换成一个空码。
 */
export function registerRemoteEntries(items: IndexCatalogItem[]): void {
  const builtinDetails = new Set(
    INDEX_CATALOG.map(e => e.detailSymbol.toUpperCase())
  );
  const next = new Map(remoteEntries.value.map(e => [e.key, e]));
  for (const item of items) {
    const detail = (item.symbol || "").toUpperCase();
    if (!detail || builtinDetails.has(detail)) continue;
    const key = keyForItem(item);
    next.set(key, toEntry(item, key));
  }
  remoteEntries.value = [...next.values()];
}

/** 测试用：清空远端条目（内置不受影响） */
export function resetRemoteEntries(): void {
  remoteEntries.value = [];
}
