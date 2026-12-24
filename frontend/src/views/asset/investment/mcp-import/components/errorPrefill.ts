/**
 * 错误行补录预填的纯口径（设计 docs/design/error-row-prefill.md）。
 *
 * 为什么是纯模块：vitest 是 node 环境（无 DOM、无 @vue/test-utils），组件不挂载
 * 测；「快照写到哪、读出来什么、raw 哪些字段进表单」全在这里才可被测。
 * storage 读写用依赖注入（sessionStorage 参数），测试传内存桩即可。
 */
export const ERROR_PREFILL_KEY = "fm:manual:error-prefill";

export interface ErrorRowPrefill {
  version: 1;
  /** 预填来源：连接器错误行（默认）或对账中心补记买入流水 */
  source?: "connector" | "reconcile";
  /** 上游操作名原文（提示条展示；不用来猜操作类型——那是第二套映射口径） */
  opName: string;
  ledgerId: number | null;
  /** 资产类型（对账中心按持仓快照带出，避免基金/股票表单口径靠猜） */
  assetType?: string;
  /** 空串 = 上游代码不可解析，不预填 */
  symbol: string;
  name: string;
  /** 空串 = 上游日期不可解析，不预填 */
  tradeDate: string;
  quantity?: number;
  price?: number;
  amount?: number;
  fee?: number;
  /** 不可导入原因（提示条展示） */
  error: string;
}

/** 与 FlowPreviewTable.RAW_FIELDS 同源的 key（数字字段子集） */
const RAW_NUMBER_KEYS = {
  quantity: ["entryCount", "transCount"],
  price: ["entryPrice"],
  amount: ["entryMoney", "transAmount", "entryCost"],
  fee: ["feeTotal"]
} as const;

type StorageLike = Pick<Storage, "getItem" | "setItem" | "removeItem">;

/** 严格正数：0 / 负 / NaN / Infinity / 空串 / 非数字一律不带（不写 0 进表单） */
function positiveOf(value: unknown): number | undefined {
  if (value === null || value === undefined || value === "") return undefined;
  const n = Number(value);
  return Number.isFinite(n) && n > 0 ? n : undefined;
}

function firstPositive(
  raw: Record<string, string | null>,
  keys: readonly string[]
): number | undefined {
  for (const key of keys) {
    const found = positiveOf(raw[key]);
    if (found !== undefined) return found;
  }
  return undefined;
}

/** raw 数值 → 预填字段（只带能解出正数的，缺的字段省略） */
export function parseRawNumbers(
  raw: Record<string, string | null>
): Pick<ErrorRowPrefill, "quantity" | "price" | "amount" | "fee"> {
  const out: Pick<ErrorRowPrefill, "quantity" | "price" | "amount" | "fee"> =
    {};
  for (const field of Object.keys(
    RAW_NUMBER_KEYS
  ) as (keyof typeof RAW_NUMBER_KEYS)[]) {
    const value = firstPositive(raw, RAW_NUMBER_KEYS[field]);
    if (value !== undefined) out[field] = value;
  }
  return out;
}

/** 错误行 → 一次性快照（真相源是 raw，不是结构化字段——后者对错误行恒为 0） */
export function buildErrorPrefill(input: {
  raw?: Record<string, string | null>;
  source?: "connector" | "reconcile";
  opName?: string;
  ledgerId?: number | null;
  symbol?: string;
  name?: string;
  tradeDate?: string;
  assetType?: string;
  error?: string | null;
}): ErrorRowPrefill {
  const raw = input.raw ?? {};
  return {
    version: 1,
    source: input.source ?? "connector",
    opName: String(raw.opName ?? input.opName ?? ""),
    ledgerId:
      typeof input.ledgerId === "number" && Number.isInteger(input.ledgerId)
        ? input.ledgerId
        : null,
    symbol: String(raw.stockCode ?? raw.fundCode ?? input.symbol ?? ""),
    name: String(raw.stockName ?? raw.fundName ?? input.name ?? ""),
    tradeDate: String(raw.entryDate ?? input.tradeDate ?? ""),
    ...(input.assetType ? { assetType: input.assetType } : {}),
    ...parseRawNumbers(raw),
    error: String(input.error ?? "")
  };
}

/** 写快照（storage 不可用静默降级，不影响主流程） */
export function saveErrorPrefill(
  data: ErrorRowPrefill,
  storage: StorageLike
): void {
  try {
    storage.setItem(ERROR_PREFILL_KEY, JSON.stringify(data));
  } catch {
    /* 私有模式 / 存储满：忽略，用户仍可手工补录 */
  }
}

/**
 * 读并**立即消费**快照（一次性，刷新/再来不会二次回填）。
 * 损坏 JSON / 版本不符 / 存储不可用 → null，静默降级为「没有预填」。
 */
export function takeErrorPrefill(storage: StorageLike): ErrorRowPrefill | null {
  let raw: string | null = null;
  try {
    raw = storage.getItem(ERROR_PREFILL_KEY);
    storage.removeItem(ERROR_PREFILL_KEY);
    if (!raw) return null;
  } catch {
    return null;
  }
  try {
    const parsed = JSON.parse(raw) as Partial<ErrorRowPrefill>;
    if (parsed?.version !== 1) return null;
    return parsed as ErrorRowPrefill;
  } catch {
    return null;
  }
}

/** 计数：提示条「已填 N 项」用（账户 + 身份 + 数值，error/opName 不算） */
export function filledFieldCount(data: ErrorRowPrefill): number {
  const fields: (keyof ErrorRowPrefill)[] = [
    "ledgerId",
    "symbol",
    "name",
    "tradeDate",
    "quantity",
    "price",
    "amount",
    "fee"
  ];
  return fields.filter(key => {
    const v = data[key];
    return v !== null && v !== undefined && v !== "";
  }).length;
}
