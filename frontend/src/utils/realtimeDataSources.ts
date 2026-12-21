// 数据源函数：JSONP 封装、超时、并发、降级
import { formatDate, formatDateTime } from "./date";

const JSONP_TIMEOUT = 5000;
const HISTORY_TIMEOUT = 8000; // 历史净值序列较大，单独放宽超时

// #2338 B判据：降级通道总量与并发上限，防「批量超时 → 全量降级 → 逐只串行」放大
// 实测：持仓 142 只基金全降级时，串行批间延迟 ~14s；设上限后最多处理前 N 个、并发 M 个
const FALLBACK_MAX_CODES = 50; // 降级通道最多处理的 codes 总数
const FALLBACK_CONCURRENCY = 3; // 降级通道最大并发数

/**
 * 第三方源挂在 `window` 上的临时全局槽位。
 *
 * 本文件的行情源都是「`<script>` 注入 + 读全局变量」的老式 JSONP：天天 `jsonpgz`、
 * 腾讯 `v_<code>`、东财 `__em*` 随机回调名。它们的变量名**在运行期拼出来**
 * （随机串 / 代码派生），既没有 d.ts，也无法逐个字段声明进 `Window`。
 *
 * 故收成一个「只含 string 键」的索引视图：写进去的是函数/字符串，读出来是 `unknown`，
 * 必须显式收窄（各解析函数与回调的入参类型），**不会回流成 `any`**。
 */
function globalSlot(): Record<string, unknown> {
  return window as unknown as Record<string, unknown>;
}

/** 天天基金单只估值（`fundgz.1234567.com.cn/js/<code>.js`）的回调载荷 */
interface TiantianFundGzPayload {
  fundcode?: string;
  /** 已公布单位净值（最近一个已确认交易日） */
  dwjz?: string;
  /** 盘中估算净值 */
  gsz?: string;
  /** 估算涨跌幅（%） */
  gszzl?: string;
  /** 净值日期 */
  jzrq?: string;
  /** 估值时刻 */
  gztime?: string;
}

/** 天天基金批量估值（`FundValuationLast`）的回调载荷 */
interface ValuationLastPayload {
  data?: Array<{
    FCODE?: string;
    SHORTNAME?: string;
    GSZ?: string;
    GSZZL?: string;
    GZTIME?: string;
    NAV?: string;
    PDATE?: string;
    /** 已公布净值的日涨跌（%）：净值公布后 GSZ/GSZZL 会变成 null，这是唯一涨幅来源 */
    NAVCHGRT?: string | number | null;
  }>;
}

/** 东财分时（`stock/trends2/get`）的回调载荷 */
interface IntradayTrendPayload {
  data?: {
    /** 昨收：分时线着色基准 */
    preClose?: number | string;
    /** 每分钟一行、逗号分隔的字段串（fields2 顺序见调用点） */
    trends?: string[];
  };
}

/** 东财 clist / ulist 的回调载荷（`diff` 结构见 `normalizeDiff`） */
interface EastmoneyListPayload {
  data?: { diff?: unknown };
}

// 纯文本 GET（带超时），用于 pingzhongdata 这类「JS 变量赋值」接口（非标准 JSONP 回调）。
async function fetchTextWithTimeout(
  url: string,
  timeout = JSONP_TIMEOUT
): Promise<string> {
  const controller = new AbortController();
  const tid = setTimeout(() => controller.abort(), timeout);
  try {
    const res = await fetch(url, { signal: controller.signal });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return await res.text();
  } finally {
    clearTimeout(tid);
  }
}

export interface Quote {
  symbol: string;
  type: "stock" | "fund";
  currentPrice: number;
  changePct: number;
  updateTime: string;
  source: "tiantian" | "sina" | "tencent" | "tiantian-batch";
  /** 基金名称（批量估值接口返回，可选；用于阶段 B 展示） */
  name?: string;
  /**
   * 上一价点（昨收 / 上一交易日净值），当日盈亏的分母（#2640）。
   *
   * 之前三个解析器都**拿到了但没往下传**：腾讯股票 `parts[4]`、天天 `dwjz`、
   * 批量接口 `NAV`（请求 FIELDS 里就带着它）。于是探市页「当日盈亏」
   * （`useExploreWatchlist.ts`）取 `quote.prevClose` 恒 undefined → 回退成
   * `prevClose = price` → **金额恒 ¥0.00**，而列看起来完全正常。
   * 缺失时（源不提供）留 undefined，由调用方降级，不要拿现价顶替。
   */
  prevClose?: number;
  /**
   * 官方确认价（收盘 / 净值）：股票=无（盘中/收盘实时价本身就由 `currentPrice`
   * 承载，无单独官方价字段）；基金=已公布单位净值（`dwjz` / `NAV`）。
   * 仅当 `confirmed === true` 时才有意义——`dayPnl.ts` 用它替换估值价算「当日盈亏」。
   */
  officialPrice?: number | null;
  /**
   * 数据源标注的价点日期（净值日期 `jzrq` / `PDATE` / 腾讯时间戳里的日期）。
   * 用于判「这份报价是不是今天的确认价」——绝不靠本地时钟猜（否则早上打开页面
   * 行情源还挂着昨天的收盘价，会被误判成今天的确认值）。
   */
  priceDate?: string | null;
  /** 行情时刻（场内用，`HH:mm`）：判是否已收盘（≥15:00 才算当日收盘价已定）。 */
  priceTime?: string | null;
}

/**
 * 将内部标准化代码转为腾讯/新浪接口所需格式
 * 内部：SH600519, SZ000001, 000001 (基金)
 * 腾讯/新浪：sh600519, sz000001, jj000001
 */
function toExternalCode(symbol: string, type: "stock" | "fund"): string {
  if (type === "fund") {
    // 基金前缀需要加 jj
    return "jj" + symbol.replace(/^(SH|SZ)/i, "");
  }
  // 股票
  const upper = symbol.toUpperCase();
  if (upper.startsWith("SH")) {
    return "sh" + symbol.substring(2);
  } else if (upper.startsWith("SZ")) {
    return "sz" + symbol.substring(2);
  }
  // 没有前缀的数字代码，根据首位判断
  return (symbol.startsWith("6") ? "sh" : "sz") + symbol;
}

// 解析腾讯行情原始字符串（v_xxx 全局变量内容，~ 分隔）。
// 基金与股票字段索引不同，统一在此处理，供单只/批量两个入口复用。
// 入参取 `unknown`：来源是运行时注入的全局变量，可能是字符串、也可能压根没写进来。
function parseTencentQuote(
  raw: unknown,
  symbol: string,
  type: "stock" | "fund"
): Quote | null {
  if (typeof raw !== "string" || !raw) return null;
  const parts = raw.split("~");
  if (type === "fund") {
    // 基金格式：代码~名称~...~当前净值~累计净值~涨跌幅~日期
    if (parts.length >= 8) {
      const price = parseFloat(parts[5]);
      const changePct = parseFloat(parts[7]);
      if (!isNaN(price)) {
        const priceDate = parts[8] || null;
        return {
          symbol,
          type: "fund",
          currentPrice: price,
          changePct: !isNaN(changePct) ? changePct : 0,
          updateTime: parts[8] || formatDate(new Date()) + " 00:00",
          source: "tencent",
          officialPrice: null,
          priceDate,
          priceTime: null
        };
      }
    }
  } else {
    // 股票格式：52 个字段，索引 3=当前价，4=昨收，32=涨跌幅，30=时间
    if (parts.length > 33) {
      const price = parseFloat(parts[3]);
      const changePct = parseFloat(parts[32]);
      const prevClose = parseFloat(parts[4]);
      if (!isNaN(price)) {
        const timeStr = parts[30] || "";
        // 腾讯时间戳 YYYYMMDDHHMMSS：统一取 HH:mm（不带秒），与全站日期时间规范一致
        const timeFormatted =
          timeStr.length >= 14
            ? timeStr.slice(8, 10) + ":" + timeStr.slice(10, 12)
            : "";
        // 行情日期/时刻来自数据源自带的时间戳：股票盘后（≥15:00）即「当日收盘价已定」，
        // 由 quoteStatus.isConfirmedQuote 据此判确认态，不靠本地时钟。
        const priceDate = timeFormatted ? formatDate(new Date()) : null;
        return {
          symbol,
          type: "stock",
          currentPrice: price,
          changePct: !isNaN(changePct) ? changePct : 0,
          prevClose: !isNaN(prevClose) && prevClose > 0 ? prevClose : undefined,
          updateTime: timeFormatted
            ? // 日期用本地时区（toISOString 取 UTC 日期凌晨会跨日），时间不带秒
              formatDate(new Date()) + " " + timeFormatted
            : formatDateTime(new Date()),
          source: "tencent",
          // 股票无单独官方价：确认价即收盘实时价（currentPrice 本身）
          officialPrice: null,
          priceDate,
          priceTime: timeFormatted || null
        };
      }
    }
  }
  return null;
}

// ──────────────────────────────────────────────
// 修复 1：天天基金（加入队列避免 window.jsonpgz 被覆盖）
// ──────────────────────────────────────────────
let tiantianQueue: (() => void) | null = null;
async function fetchTiantian(code: string): Promise<Quote | null> {
  return new Promise(resolve => {
    const checkQueue = () => {
      if (tiantianQueue !== null) {
        // 如果队列正在占用，10ms 后重试
        setTimeout(checkQueue, 10);
        return;
      }
      // 锁定队列
      tiantianQueue = () => {};

      const script = document.createElement("script");
      const timeoutId = setTimeout(() => {
        cleanup();
        tiantianQueue = null;
        resolve(null);
      }, JSONP_TIMEOUT);

      function cleanup() {
        clearTimeout(timeoutId);
        delete globalSlot().jsonpgz;
        if (script.parentNode) script.parentNode.removeChild(script);
      }

      // 注册天天基金固定全局回调
      globalSlot().jsonpgz = (data: TiantianFundGzPayload | null) => {
        cleanup();
        tiantianQueue = null; // 释放队列
        if (data && data.fundcode && (data.gsz || data.dwjz)) {
          // dwjz = 最近一个已确认交易日的单位净值；jzrq = 该净值日期。
          // 基金净值公布后 jzrq 会推到当天，dwjz 随之变成当日确认净值——
          // 这正是「净值已更新」的信号（见 quoteStatus.isConfirmedQuote）。
          const prevNav = parseFloat(data.dwjz ?? "");
          const officialPrice = !isNaN(prevNav) && prevNav > 0 ? prevNav : null;
          const gsz = parseFloat(data.gsz ?? "");
          // 净值公布后源端会把 gsz 清成 null，只剩 dwjz（= 今日确认净值）。
          // 只认 gsz 的话这只基金会被判「取不到」，盘后「当日盈亏」就是空白。
          const price = !isNaN(gsz) && gsz > 0 ? gsz : (officialPrice ?? NaN);
          if (!isFinite(price)) {
            resolve(null);
            return;
          }
          const gzTime = data.gztime || "";
          resolve({
            symbol: code,
            type: "fund",
            currentPrice: price,
            changePct: parseFloat(data.gszzl || "0"),
            prevClose: officialPrice ?? undefined,
            updateTime: gzTime,
            source: "tiantian",
            officialPrice,
            priceDate: data.jzrq || null,
            priceTime: gzTime.split(" ")[1]?.slice(0, 5) || null
          });
        } else {
          resolve(null);
        }
      };

      script.src = `https://fundgz.1234567.com.cn/js/${code}.js?rt=${Date.now()}`;
      script.onerror = () => {
        cleanup();
        tiantianQueue = null;
        resolve(null);
      };
      document.body.appendChild(script);
    };
    checkQueue();
  });
}

// ──────────────────────────────────────────────
// 修复 2：腾讯财经（改用 `<script>` 注入 + 读取全局变量 `v_xxx`）
// ──────────────────────────────────────────────
// ─── 腾讯财经 (备用) ───
async function fetchTencentData(
  code: string,
  type: "stock" | "fund"
): Promise<Quote | null> {
  return new Promise(resolve => {
    const fullCode = toExternalCode(code, type);
    const varName = `v_${fullCode}`;
    const script = document.createElement("script");
    const timeoutId = setTimeout(() => {
      cleanup();
      resolve(null);
    }, JSONP_TIMEOUT);

    function cleanup() {
      clearTimeout(timeoutId);
      // 移除 DOM
      if (script.parentNode) script.parentNode.removeChild(script);
      // 释放全局变量（注意：不能污染后续的请求，但必须在读取完后删）
      delete globalSlot()[varName];
    }

    script.onload = () => {
      // 首先立刻读取全局挂载的变量，再清理 DOM 和全局变量
      const raw = globalSlot()[varName];
      cleanup();
      resolve(parseTencentQuote(raw, code, type));
    };

    script.onerror = () => {
      cleanup();
      resolve(null);
    };
    script.src = `https://qt.gtimg.cn/q=${fullCode}`;
    document.body.appendChild(script);
  });
}

// ──────────────────────────────────────────────
// 修复 3：统一请求（优化优先级）
// ──────────────────────────────────────────────
// ──────────────────────────────────────────────
// 阶段 A（#990）：批量数据源（来自 jigu 复盘，见 docs/spec/realtime-data-source-switching.md）
// ──────────────────────────────────────────────

// 腾讯多 code 批量：一次请求拿全部（qt.gtimg.cn/q=sh600519,sz000001,...）
// 返回 Map<symbol, Quote>，未命中的不进 map（由调用方决定降级）。
async function fetchTencentBatch(
  symbols: string[],
  type: "stock" | "fund"
): Promise<Map<string, Quote>> {
  const result = new Map<string, Quote>();
  const valid = symbols
    .map(s => ({ symbol: s, full: toExternalCode(s, type) }))
    .filter(x => x.full);
  if (valid.length === 0) return result;

  return new Promise(resolve => {
    const varNames = valid.map(x => `v_${x.full}`);
    const script = document.createElement("script");
    const timeoutId = setTimeout(() => {
      cleanup();
      resolve(result);
    }, JSONP_TIMEOUT);

    function cleanup() {
      clearTimeout(timeoutId);
      if (script.parentNode) script.parentNode.removeChild(script);
      varNames.forEach(n => delete globalSlot()[n]);
    }

    script.onload = () => {
      valid.forEach(({ symbol, full }) => {
        const raw = globalSlot()[`v_${full}`];
        const q = parseTencentQuote(raw, symbol, type);
        if (q) result.set(symbol, q);
      });
      cleanup();
      resolve(result);
    };

    script.onerror = () => {
      cleanup();
      resolve(result);
    };
    script.src = `https://qt.gtimg.cn/q=${valid.map(x => x.full).join(",")}`;
    document.body.appendChild(script);
  });
}

/**
 * 腾讯指数行情（#watchlist 顶部大盘条）：直接传外部码，**支持 hk/us 前缀的指数**
 * （`hkHSI` 恒生、`usIXIC` 纳斯达克），不经由 `toExternalCode`（后者只认 SH/SZ
 * 加 6 位数字，会把港股/美股指数码错拼成 `szHKHSI`）。
 *
 * 返回 Map<externalCode, Quote>；指数与股票同为 52 字段格式，故复用 `parseTencentQuote`
 * 且 type 取 `"stock"`（parts[3]=点位，parts[4]=昨收，parts[32]=涨跌幅）。
 * 失败时该码不进 map，由调用方决定降级（如保留上一值）。
 */
export async function fetchTencentIndexQuotes(
  externalCodes: string[]
): Promise<Map<string, Quote>> {
  const result = new Map<string, Quote>();
  const valid = externalCodes.filter(Boolean);
  if (valid.length === 0) return result;

  return new Promise(resolve => {
    const script = document.createElement("script");
    const timeoutId = setTimeout(() => {
      cleanup();
      resolve(result);
    }, JSONP_TIMEOUT);

    function cleanup() {
      clearTimeout(timeoutId);
      if (script.parentNode) script.parentNode.removeChild(script);
      valid.forEach(c => delete globalSlot()[`v_${c}`]);
    }

    script.onload = () => {
      valid.forEach(code => {
        const raw = globalSlot()[`v_${code}`];
        const q = parseTencentQuote(raw, code.toUpperCase(), "stock");
        if (q) result.set(code, q);
      });
      cleanup();
      resolve(result);
    };

    script.onerror = () => {
      cleanup();
      resolve(result);
    };
    script.src = `https://qt.gtimg.cn/q=${valid.join(",")}`;
    document.body.appendChild(script);
  });
}

// 天天基金批量估值（FundValuationLast）：一次最多 50 个 FCODES，带 10s 内存缓存去重，
// 避免同一轮并发重复请求。未返回的 code 通过 missing 暴露给调用方做降级（missing 不缓存）。
const FUND_VALUATION_LAST_BATCH_SIZE = 50;
const VALUATION_CACHE_TTL = 10000;
interface CachedValuation {
  time: number;
  map: Map<string, Quote>;
}
const valuationBatchCache = new Map<string, CachedValuation>();

export async function fetchFundValuationLastBatch(
  codes: string[]
): Promise<{ map: Map<string, Quote>; missing: string[] }> {
  const sorted = [...new Set(codes.map(c => c.toUpperCase()))].sort();
  const key = sorted.join(",");
  const cached = valuationBatchCache.get(key);
  if (cached && Date.now() - cached.time < VALUATION_CACHE_TTL) {
    // 命中缓存只复用成功结果；missing 不缓存（避免临时网络抖动把码误判为永久缺失），
    // 由调用方降级通道按限流重试。
    return { map: cached.map, missing: [] };
  }

  const result = new Map<string, Quote>();
  const missing = new Set<string>();
  const batches: string[][] = [];
  for (let i = 0; i < sorted.length; i += FUND_VALUATION_LAST_BATCH_SIZE) {
    batches.push(sorted.slice(i, i + FUND_VALUATION_LAST_BATCH_SIZE));
  }

  await Promise.all(
    batches.map(
      batch =>
        new Promise<void>(resolve => {
          const fcodes = batch.join(",");
          const cb = "__ttjjVal" + Math.random().toString(36).slice(2);
          const url = `https://fundcomapi.tiantianfunds.com/mm/newCore/FundValuationLast?FCODES=${fcodes}&FIELDS=FCODE,SHORTNAME,GSZZL,GZTIME,GSZ,NAV,PDATE,NAVCHGRT&_=${Date.now()}`;
          const script = document.createElement("script");
          const timeoutId = setTimeout(() => {
            cleanup();
            batch.forEach(c => missing.add(c));
            resolve();
          }, JSONP_TIMEOUT);

          function cleanup() {
            clearTimeout(timeoutId);
            if (script.parentNode) script.parentNode.removeChild(script);
            delete globalSlot()[cb];
          }

          globalSlot()[cb] = (json: ValuationLastPayload | null) => {
            cleanup();
            const list = json?.data ?? [];
            const got = new Set<string>();
            for (const it of list) {
              const code = String(it.FCODE || "").toUpperCase();
              if (!code) continue;
              got.add(code);
              const gsz = parseFloat(String(it.GSZ ?? ""));
              const gszzl = parseFloat(String(it.GSZZL ?? ""));
              // NAV = 已公布单位净值（披露后即为**今日**净值）；PDATE = 该净值日期。
              const nav = parseFloat(String(it.NAV ?? ""));
              const navchg = parseFloat(String(it.NAVCHGRT ?? ""));
              const officialPrice = !isNaN(nav) && nav > 0 ? nav : null;
              // ⚠️ 净值公布后源端把 GSZ / GSZZL 清成 null，只剩 NAV + NAVCHGRT。
              // 旧实现只认 GSZ，于是**盘后所有基金都被判成「没取到」**→ 进 missing 降级
              // 通道 → 降级上限 50 只、每只还要打一次已下线的 fundgz → 几百只基金
              // 大面积拿不到行情 ⇒ 自选页「当日盈亏」列盘后整列 `--`
              // （用户 2026-12-21 23:00 实测：股票有、基金全空）。
              // 故：GSZ 缺失时回落 NAV（确认价），涨跌幅回落 NAVCHGRT。
              const price = !isNaN(gsz) && gsz > 0 ? gsz : officialPrice;
              if (price != null) {
                const changePct = !isNaN(gszzl)
                  ? gszzl
                  : !isNaN(navchg)
                    ? navchg
                    : 0;
                result.set(code, {
                  symbol: code,
                  type: "fund",
                  currentPrice: price,
                  changePct,
                  prevClose: officialPrice ?? undefined,
                  updateTime:
                    it.GZTIME ||
                    (it.PDATE
                      ? `${it.PDATE} 00:00`
                      : formatDate(new Date()) + " 00:00"),
                  source: "tiantian-batch",
                  name: it.SHORTNAME,
                  officialPrice,
                  priceDate: it.PDATE || null,
                  priceTime: null
                });
              }
            }
            batch.forEach(c => {
              if (!got.has(c.toUpperCase())) missing.add(c);
            });
            resolve();
          };

          script.onerror = () => {
            cleanup();
            batch.forEach(c => missing.add(c));
            resolve();
          };
          script.src = `${url}&callback=${cb}`;
          document.body.appendChild(script);
        })
    )
  );

  valuationBatchCache.set(key, { time: Date.now(), map: result });
  return { map: result, missing: [...missing] };
}

// ──────────────────────────────────────────────
// 盘中分时（#2640）：自选「走势」列盘中画当日分时，收盘后回落日线
// ──────────────────────────────────────────────
/**
 * 东财分时（`push2his.eastmoney.com/api/qt/stock/trends2/get`）产物。
 *
 * 为什么不用腾讯 `web.ifzq.gtimg.cn/appstock/app/minute/query`：两者实测都可用，
 * 但东财**同一个响应里直接给 `preClose`**，而腾讯分时只给「分钟价 + 累计量额」，
 * 昨收得再拼一次 `qt.gtimg.cn`；分时线着色恰恰需要昨收（涨跌基准），
 * 一次请求拿全比两次请求拼装稳。
 *
 * ⚠️ 场外基金**没有**可用的估值分时源（2026-10-26 实测三家均失败：新浪
 * `getEstimateNetworthPic` 已下线、东财 mobapi `FundValuationDetail` 返回
 * `Datas: null`、天天只给「当前 GSZ 一个值」）。基金行盘中只能继续显示日线，
 * 由 renderer 在 title 里说明，不要在此处拿日线冒充分时。
 */
export interface IntradayTrend {
  /** 分时收盘价序列（按时间升序，09:30 → 最新） */
  points: number[];
  /** 昨收：分时线的涨跌基准（着色按「现价 vs 昨收」，不是「现价 vs 开盘」） */
  prevClose: number;
}

/**
 * 分时缓存 TTL = 60s。
 *
 * 分时是**单码一请求**，N 行 = N 请求/轮；调用方已限定「当前页 + 已开实时」，
 * 这里再按 symbol 钉 60s，保证同一标的在一分钟内的多次轮询 tick 只打一枪
 * （页面默认刷新档位 15/30s 都比它短）。
 */
const INTRADAY_CACHE_TTL = 60 * 1000;
const intradayCache = new Map<string, { time: number; trend: IntradayTrend }>();

/** 去掉 SH/SZ 前缀，只留 6 位数字码 */
function bareCode(symbol: string): string {
  return symbol.replace(/^(SH|SZ)/i, "");
}

/**
 * 内部代码 → 东财 secid（`<market>.<code>`，1=沪 / 0=深）。
 *
 * 优先用后端下发的 `market`（SH/SZ，交易所维度，`MARKET_LABELS` 里的口径）；
 * 缺失时按代码首位兜底：6/9=沪A/沪B、5=沪基金、11=沪可转债；
 * 0/3=深A、1x=深基金/深可转债、2=深B。
 */
export function toEastmoneySecid(
  symbol: string,
  market?: string | null
): string | null {
  const code = bareCode(symbol);
  if (!/^\d{6}$/.test(code)) return null;
  const m = (market || "").toUpperCase();
  if (m === "SH") return `1.${code}`;
  if (m === "SZ") return `0.${code}`;
  return /^(6|9|5|11)/.test(code) ? `1.${code}` : `0.${code}`;
}

/**
 * 取单只场内标的的当日分时。失败（无源 / 网络 / 该码无分时）返回 null，
 * 由调用方回落日线 sparkline —— 不抛错、不阻塞列表。
 */
/**
 * 按东财 secid 取当日分时（#990 个股 + #watchlist 指数 banner 共用）。
 *
 * 抽这一层是为了让指数也能画分时：指数 secid 不遵循 `toEastmoneySecid` 的
 * 「6 位数字 + SH/SZ」规则（如上证指数 `1.000001`、恒生 `100.HSI`、纳指 `100.IXIC`），
 * 调用方直接传 secid 即可，A 股个股仍走 `fetchIntradayTrend(symbol, market)`。
 */
export async function fetchIntradayTrendBySecid(
  secid: string
): Promise<IntradayTrend | null> {
  const key = `secid:${secid}`;
  const cached = intradayCache.get(key);
  if (cached && Date.now() - cached.time < INTRADAY_CACHE_TTL) {
    return cached.trend;
  }

  return new Promise(resolve => {
    const cb = "__emTrend" + Math.random().toString(36).slice(2);
    const script = document.createElement("script");
    const timeoutId = setTimeout(() => {
      cleanup();
      resolve(null);
    }, JSONP_TIMEOUT);

    function cleanup() {
      clearTimeout(timeoutId);
      if (script.parentNode) script.parentNode.removeChild(script);
      delete globalSlot()[cb];
    }

    globalSlot()[cb] = (json: IntradayTrendPayload | null) => {
      cleanup();
      const data = json?.data;
      const lines = data?.trends ?? [];
      const points: number[] = [];
      for (const line of lines) {
        // fields2 顺序：f51 时间, f52 开, f53 收, f54 高, f55 低, f56 量, f57 额, f58 均价
        const close = parseFloat(String(line).split(",")[2]);
        if (!isNaN(close) && close > 0) points.push(close);
      }
      const prevClose = parseFloat(String(data?.preClose ?? ""));
      if (points.length < 2 || !(prevClose > 0)) {
        resolve(null);
        return;
      }
      const trend: IntradayTrend = { points, prevClose };
      intradayCache.set(key, { time: Date.now(), trend });
      resolve(trend);
    };

    script.onerror = () => {
      cleanup();
      resolve(null);
    };
    script.src =
      "https://push2his.eastmoney.com/api/qt/stock/trends2/get" +
      `?secid=${secid}&fields1=f1,f2,f3,f4,f5,f6,f7,f8` +
      "&fields2=f51,f52,f53,f54,f55,f56,f57,f58" +
      `&ndays=1&iscr=0&cb=${cb}&_=${Date.now()}`;
    document.body.appendChild(script);
  });
}

export async function fetchIntradayTrend(
  symbol: string,
  market?: string | null
): Promise<IntradayTrend | null> {
  const key = `${(market || "").toUpperCase()}:${symbol}`;
  const cached = intradayCache.get(key);
  if (cached && Date.now() - cached.time < INTRADAY_CACHE_TTL) {
    return cached.trend;
  }
  const secid = toEastmoneySecid(symbol, market);
  if (!secid) return null;
  return fetchIntradayTrendBySecid(secid);
}

// ──────────────────────────────────────────────
// 东财资金流（#watchlist 资金面卡 / 自选股主力净流入 + 所属板块）
// ──────────────────────────────────────────────
/**
 * 个股资金流结果。
 * - `mainInflow`：主力净流入（元），null = 无数据 / 该标的无此口径（基金/指数/可转债）。
 * - `sector`：所属行业 / 板块名（东财 f100），null = 无。
 */
export interface StockFundFlow {
  mainInflow: number | null;
  sector: string | null;
}

/** 板块资金流（行业板块主力净流入排名）。 */
export interface SectorFundFlow {
  /** 板块代码（BKxxxx） */
  code: string;
  /** 板块名称 */
  name: string;
  /** 主力净流入（元） */
  mainInflow: number;
  /** 涨跌幅（%） */
  changePct: number;
}

/**
 * 内部 symbol → 东财资金流 secid。仅股票/ETF 适用（基金/指数/可转债无主力资金流口径）。
 * - A 股：`SH600519` / `600519` → 复用 `toEastmoneySecid`（SH=1 / SZ=0）。
 * - 港股：`HK00700` → `116.00700`（东财港股市场码 116）。
 * - 美股：`US:AAPL` / `USNVDA` → `105.<bare>`（东财美股市场码 105）。
 * 其余（非 stock/etf）→ null。
 */
export function toEastmoneyFundFlowSecid(
  symbol: string,
  assetType?: string
): string | null {
  const type = (assetType || "").toLowerCase();
  if (type !== "stock" && type !== "etf") return null;
  const upper = symbol.toUpperCase();
  if (upper.startsWith("HK")) {
    const bare = symbol.replace(/^HK/i, "");
    return /^\d{1,5}$/.test(bare) ? `116.${bare}` : null;
  }
  if (upper.startsWith("US")) {
    const bare = symbol.replace(/^US:?/i, "");
    return bare ? `105.${bare}` : null;
  }
  // A 股（可能带 SH/SZ 前缀或裸 6 位），market 未知时靠 toEastmoneySecid 按首位兜底
  return toEastmoneySecid(symbol, undefined);
}

/** 东财 clist/ulist 的单条记录：字段名（f3/f12/f14/f62…）由接口约定，取到就转，不做静态声明 */
type DiffRecord = Record<string, unknown>;

/** 把东财 clist/ulist 的 diff（可能是数组或「下标 → 对象」的字典）归一为数组 */
function normalizeDiff(diff: unknown): DiffRecord[] {
  if (Array.isArray(diff)) return diff as DiffRecord[];
  if (diff && typeof diff === "object")
    return Object.values(diff as Record<string, unknown>) as DiffRecord[];
  return [];
}

/**
 * 个股主力净流入 + 所属行业（东财 `ulist.np/get`，按 secids 批量，一次请求）。
 * 返回按内部 symbol 索引的结果；无资金流口径的标的（基金/指数/可转债）不进 map。
 * 失败 / 超时 → 返回空 map（由调用方决定降级，不抛错、不阻塞列表）。
 */
export async function fetchStockFundFlow(
  items: { symbol: string; asset_type?: string }[]
): Promise<Map<string, StockFundFlow>> {
  const result = new Map<string, StockFundFlow>();
  const entries = items
    .map(it => {
      const secid = toEastmoneyFundFlowSecid(it.symbol, it.asset_type);
      return secid ? { symbol: it.symbol, secid } : null;
    })
    .filter((x): x is { symbol: string; secid: string } => x !== null);
  if (entries.length === 0) return result;

  const codeToSymbol = new Map<string, string>();
  for (const e of entries) codeToSymbol.set(e.secid.split(".")[1], e.symbol);
  const secids = entries.map(e => e.secid).join(",");

  return new Promise(resolve => {
    const cb = "__emFlow" + Math.random().toString(36).slice(2);
    const script = document.createElement("script");
    const timeoutId = setTimeout(() => {
      cleanup();
      resolve(result);
    }, JSONP_TIMEOUT);

    function cleanup() {
      clearTimeout(timeoutId);
      if (script.parentNode) script.parentNode.removeChild(script);
      delete globalSlot()[cb];
    }

    globalSlot()[cb] = (json: EastmoneyListPayload | null) => {
      cleanup();
      const diff = normalizeDiff(json?.data?.diff);
      for (const d of diff) {
        const code = String(d.f12 ?? "");
        const symbol = codeToSymbol.get(code);
        if (!symbol) continue;
        result.set(symbol, {
          mainInflow: typeof d.f62 === "number" ? d.f62 : null,
          sector: d.f100 ? String(d.f100) : null
        });
      }
      resolve(result);
    };

    script.onerror = () => {
      cleanup();
      resolve(result);
    };
    script.src =
      "https://push2.eastmoney.com/api/qt/ulist.np/get" +
      `?secids=${secids}&fields=f12,f14,f62,f100&fltt=2` +
      `&cb=${cb}&_=${Date.now()}`;
    document.body.appendChild(script);
  });
}

/**
 * 行业板块主力资金流（东财 `clist/get`，`fs=m:90+t:2`）。
 *
 * 返回「流入前 limit + 流出前 limit」合并后的**降序**数组，由调用方自行取头尾。
 *
 * WHY 两个请求：该口径下行业板块有 496 个，`po=1`（按净流入降序）只给最大的一批——
 * 只看它永远拿不到「流出居前」，这也是此前资金面卡只能展示流入榜、并把流入前 8 里
 * 的负值误称「流出居前」的根因。故并发两次：
 *   - `po=1` → 净流入最大的一批；
 *   - `po=0` → 净流入最小的一批（升序即最负在前）。
 * 单侧失败只丢那一侧（返回空数组），不影响另一侧展示。
 */
export async function fetchSectorFundFlow(
  limit = 20
): Promise<SectorFundFlow[]> {
  const [inflow, outflow] = await Promise.all([
    fetchSectorFlowPage(limit, 1),
    fetchSectorFlowPage(limit, 0)
  ]);
  const seen = new Set<string>();
  const merged: SectorFundFlow[] = [];
  for (const sector of [...inflow, ...outflow]) {
    if (seen.has(sector.code)) continue;
    seen.add(sector.code);
    merged.push(sector);
  }
  return merged.sort((a, b) => b.mainInflow - a.mainInflow);
}

/**
 * 单页板块资金流：`po=1` 降序（流入头部）/ `po=0` 升序（流出头部）。
 * 失败 / 超时 → 空数组。
 */
function fetchSectorFlowPage(
  limit: number,
  po: 1 | 0
): Promise<SectorFundFlow[]> {
  return new Promise(resolve => {
    const cb = "__emSector" + Math.random().toString(36).slice(2) + "_" + po;
    const script = document.createElement("script");
    const timeoutId = setTimeout(() => {
      cleanup();
      resolve([]);
    }, JSONP_TIMEOUT);

    function cleanup() {
      clearTimeout(timeoutId);
      if (script.parentNode) script.parentNode.removeChild(script);
      delete globalSlot()[cb];
    }

    globalSlot()[cb] = (json: EastmoneyListPayload | null) => {
      cleanup();
      const list: SectorFundFlow[] = normalizeDiff(json?.data?.diff)
        .map(d => ({
          code: String(d.f12 ?? ""),
          name: String(d.f14 ?? ""),
          // 停牌 / 无资金流口径的板块给 NaN，下面统一滤掉——早先兜底成 0
          // 会把它们排到榜单中间，污染「居前」的口径
          mainInflow: typeof d.f62 === "number" ? d.f62 : NaN,
          // f3 在 fltt=2 下已经是百分数（0.31 = 0.31%），不要再除 100
          changePct: typeof d.f3 === "number" ? d.f3 : 0
        }))
        .filter((s: SectorFundFlow) => s.name && Number.isFinite(s.mainInflow));
      resolve(list);
    };

    script.onerror = () => {
      cleanup();
      resolve([]);
    };
    script.src =
      "https://push2.eastmoney.com/api/qt/clist/get" +
      `?pn=1&pz=${limit}&po=${po}&np=1&fltt=2&invt=2&fid=f62` +
      "&fs=m:90+t:2" +
      "&fields=f12,f14,f62,f3" +
      `&cb=${cb}&_=${Date.now()}`;
    document.body.appendChild(script);
  });
}

// 历史净值走势（pingzhongdata / 东方财富底层）：统一 Sparkline 历史源，
// 替代「前端本地轮询累积缓存」（用户久未登录/换设备会丢数据）。
// 返回按时间升序的净值序列，调用方按 rangeDays 切片。
const historyCache = new Map<string, { time: number; points: number[] }>();
const HISTORY_CACHE_TTL = 5 * 60 * 1000;

export async function fetchFundHistory(
  code: string,
  rangeDays = 30
): Promise<number[]> {
  const cached = historyCache.get(code);
  if (cached && Date.now() - cached.time < HISTORY_CACHE_TTL) {
    return cached.points;
  }
  const url = `https://fundgz.1234567.com.cn/pingzhongdata/${code}.js?_=${Date.now()}`;
  try {
    const text = await fetchTextWithTimeout(url, HISTORY_TIMEOUT);
    const m = text.match(/Data_netWorthTrend\s*=\s*(\[[\s\S]*?\]);/);
    if (!m) return [];
    const arr = JSON.parse(m[1]) as { y: number }[];
    const all = arr
      .map(p => Number(p.y))
      .filter(v => !isNaN(v))
      .reverse(); // 接口返回按时间降序，转升序
    const points = all.slice(0, rangeDays);
    historyCache.set(code, { time: Date.now(), points });
    return points;
  } catch (e) {
    console.warn("[realtime] 历史净值获取失败:", code, e);
    return [];
  }
}

// ─── 统一获取行情（支持智能类型重试降级） ───
export async function fetchQuote(
  code: string,
  type: "stock" | "fund"
): Promise<Quote | null> {
  // 1. 先尝试用户给定的 type
  if (type === "fund") {
    // 主：天天基金
    const tiantian = await fetchTiantian(code);
    if (tiantian && isToday(tiantian.updateTime)) return tiantian;
    // 备：腾讯基金
    const tencent = await fetchTencentData(code, type);
    if (tencent) return tencent;

    // 🔥【关键降级】如果基金接口没拿到，且代码以 SZ/SH 开头，尝试转换为股票抓取！
    if (/^(SZ|SH)/i.test(code)) {
      const tencentStock = await fetchTencentData(code, "stock");
      if (tencentStock) return tencentStock;
    }
  } else {
    // 主：腾讯股票
    const tencent = await fetchTencentData(code, type);
    if (tencent) return tencent;

    // 🔥【关键降级】如果股票接口没拿到，且代码是纯数字（没有前缀），尝试转换为基金抓取！
    if (!/^[A-Za-z]/.test(code)) {
      const tencentFund = await fetchTencentData(code, "fund");
      if (tencentFund) return tencentFund;
    }
  }

  return null; // 完全失败，由调用方降级到静态数据
}

// ─── 判断是否今日（本地时区；用 toISOString 取 UTC 日期在凌晨会跨日误判） ───
function isToday(timeStr: string): boolean {
  if (!timeStr) return false;
  const dateStr = timeStr.split(" ")[0];
  const now = new Date();
  const localDate = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(
    2,
    "0"
  )}-${String(now.getDate()).padStart(2, "0")}`;
  return dateStr === localDate;
}

// ─── 批量请求（阶段 A：分流批量源） ───
// 基金：优先天天批量估值（FundValuationLast，一次 50 个），未命中降级到单只 fundgz；
// 股票：腾讯多 code 批量（一次请求全部）。两类各只发 1~⌈N/50⌉ 次请求，远少于逐个抓取。
export async function batchFetchQuotes(
  codes: { symbol: string; type: "stock" | "fund" }[]
): Promise<Map<string, Quote>> {
  const results = new Map<string, Quote>();
  if (codes.length === 0) return results;

  const funds = codes.filter(c => c.type === "fund").map(c => c.symbol);
  const stocks = codes.filter(c => c.type === "stock").map(c => c.symbol);

  if (funds.length > 0) {
    const { map: fundMap, missing } = await fetchFundValuationLastBatch(funds);
    fundMap.forEach((q, sym) => results.set(sym, q));
    if (missing.length > 0) {
      // 降级：逐个走原 fetchQuote（fundgz 队列 + 腾讯基金/股票转换重试）
      const fb = await batchFetchQuotesFallback(
        missing.map(s => ({ symbol: s, type: "fund" as const }))
      );
      fb.forEach((q, sym) => {
        if (!results.has(sym)) results.set(sym, q);
      });
    }
  }

  if (stocks.length > 0) {
    const stockMap = await fetchTencentBatch(stocks, "stock");
    stockMap.forEach((q, sym) => results.set(sym, q));
  }

  return results;
}

// 原逐个抓取逻辑（保留作基金批量未命中的降级通道）。含基金→股票的智能类型重试。
// #2338 B判据：限制降级通道总量与并发，防批量接口抖动时全量降级成串行放大器
async function batchFetchQuotesFallback(
  codes: { symbol: string; type: "stock" | "fund" }[]
): Promise<Map<string, Quote>> {
  const results = new Map<string, Quote>();

  // 总量上限：只处理前 FALLBACK_MAX_CODES 个，超出部分记录警告并跳过
  const limitedCodes = codes.slice(0, FALLBACK_MAX_CODES);
  if (limitedCodes.length < codes.length) {
    console.warn(
      `[realtimeDataSources] 降级通道触及总量上限 ${FALLBACK_MAX_CODES}，` +
        `原 ${codes.length} 个 codes 截断为 ${limitedCodes.length} 个`
    );
  }

  // 并发控制：用简单的信号量模式（最多 FALLBACK_CONCURRENCY 个并发）
  const concurrency = FALLBACK_CONCURRENCY;
  let running = 0;
  let index = 0;

  async function runNext(): Promise<void> {
    if (index >= limitedCodes.length) return;
    const current = index++;
    running++;
    try {
      const { symbol, type } = limitedCodes[current];
      const quote = await fetchQuote(symbol, type);
      if (quote) results.set(symbol, quote);
    } finally {
      running--;
      if (running < concurrency && index < limitedCodes.length) {
        await runNext();
      }
    }
  }

  // 启动初始并发
  const initial = Math.min(concurrency, limitedCodes.length);
  await Promise.all(Array.from({ length: initial }, () => runNext()));

  return results;
}
