// frontend/src/utils/nationalTeamSources.ts
//
// 「国家队ETF（汪汪队）」探市档的数据接入层（纯前端，不写业务后端、不落库）。
//
// 两个公开源：
//   1. 主源 funddb（韭圈儿）：`ai2.jiucaishuo.com` 的 `feature-indicators?type=汪汪队跟踪`
//      返回每日看板 URL 列表（CORS 开放）→ 取当日 HTML（file1.jiucaishuo.com，ACAO:*）→
//      抽取内嵌的 `window.SNAPSHOT` JSON（结构化，含 24 只 / 汇金年报持仓 / 规模 / 份额历史）。
//   2. 兜底/增强 da.cony.fun：3 个静态 JSON（经 `/ext-cony` 同源转发，因其未开放 CORS）。
//
// 归一化到 `NtUnified`，并按「funddb 主、cony 兜底/补强」的规则合并。

import type {
  ConyBacktestData,
  ConyBundle,
  ConyShareData,
  ConyShareRow,
  ConySignalData,
  FunddbItem,
  FunddbSnapshot,
  NtBacktest,
  NtEtfRow,
  NtSignal,
  NtUnified,
  NtWindows
} from "@/types/nationalTeam";

/** da.cony.fun 走同源转发（vite proxy 开发 / vercel rewrite 生产） */
const CONY_BASE = "/ext-cony";
const FUNDDB_LIST_URL =
  "https://ai2.jiucaishuo.com/api/feature-indicators?type=" +
  encodeURIComponent("汪汪队跟踪");

async function fetchWithTimeout(
  url: string,
  timeoutMs: number
): Promise<Response> {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    return await fetch(url, {
      signal: ctrl.signal,
      headers: { Accept: "application/json, text/html, */*" }
    });
  } finally {
    clearTimeout(timer);
  }
}

async function getJson<T>(url: string, timeoutMs = 15000): Promise<T> {
  const res = await fetchWithTimeout(url, timeoutMs);
  if (!res.ok) throw new Error(`${url} HTTP ${res.status}`);
  return (await res.json()) as T;
}

/** 从每日看板 HTML 里安全抽取 `window.SNAPSHOT = {...}`（括号配对，尊重字符串转义） */
export function extractSnapshotJson(html: string): FunddbSnapshot {
  const key = "window.SNAPSHOT";
  const k = html.indexOf(key);
  if (k < 0) throw new Error("未找到 window.SNAPSHOT");
  const braceStart = html.indexOf("{", html.indexOf("=", k));
  if (braceStart < 0) throw new Error("SNAPSHOT 起始缺失");
  let depth = 0;
  let inStr = false;
  let esc = false;
  let end = -1;
  for (let i = braceStart; i < html.length; i++) {
    const ch = html[i];
    if (inStr) {
      if (esc) esc = false;
      else if (ch === "\\") esc = true;
      else if (ch === '"') inStr = false;
    } else if (ch === '"') {
      inStr = true;
    } else if (ch === "{") {
      depth++;
    } else if (ch === "}") {
      depth--;
      if (depth === 0) {
        end = i;
        break;
      }
    }
  }
  if (end < 0) throw new Error("SNAPSHOT 括号不匹配");
  return JSON.parse(html.slice(braceStart, end + 1)) as FunddbSnapshot;
}

/** 主源：取 funddb 最新一期看板并解析出 SNAPSHOT */
export async function fetchFunddbSnapshot(): Promise<FunddbSnapshot> {
  const list = await getJson<{
    code?: number;
    data?: { date: string; url: string }[];
  }>(FUNDDB_LIST_URL, 20000);
  const arr = Array.isArray(list?.data) ? list.data : [];
  if (!arr.length) throw new Error("funddb 看板列表为空");
  const latest = arr
    .slice()
    .sort((a, b) => (b.date || "").localeCompare(a.date || ""))[0];
  if (!latest?.url) throw new Error("funddb 看板链接缺失");
  const res = await fetchWithTimeout(latest.url, 30000);
  if (!res.ok) throw new Error(`funddb 看板 HTML HTTP ${res.status}`);
  return extractSnapshotJson(await res.text());
}

/** 兜底/增强源：da.cony.fun 三份 JSON（同源转发） */
export async function fetchConyBundle(): Promise<ConyBundle> {
  const [data, share, backtest] = await Promise.all([
    getJson<ConySignalData>(`${CONY_BASE}/data.json`),
    getJson<ConyShareData>(`${CONY_BASE}/share_data.json`),
    getJson<ConyBacktestData>(`${CONY_BASE}/etf_backtest_data.json`)
  ]);
  return { data, share, backtest };
}

// ============================ 归一化 ============================

function numOrNull(v: unknown): number | null {
  const n = typeof v === "number" ? v : typeof v === "string" ? Number(v) : NaN;
  return Number.isFinite(n) ? n : null;
}

function round2(n: number): number {
  return Math.round(n * 100) / 100;
}

function sumBy<T>(
  arr: readonly T[],
  pick: (x: T) => number | null | undefined
): number | null {
  let s = 0;
  let any = false;
  for (const x of arr) {
    const v = pick(x);
    if (typeof v === "number" && Number.isFinite(v)) {
      s += v;
      any = true;
    }
  }
  return any ? round2(s) : null;
}

/** 深市 ETF 代码（159 / 16x 等），其余按沪市处理用于份额新鲜度提示 */
function isSzCode(code: string): boolean {
  return /^(15|16)/.test(code);
}

function fmtDate(raw: string): string {
  if (!raw) return "";
  const s = String(raw).replace(/-/g, "");
  if (s.length === 8)
    return `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6, 8)}`;
  return String(raw);
}

/** 由 shares / prev_shares 推算日净申赎（亿元）：(份变动 / 1e8) × 价 */
function deriveNet(it: FunddbItem, price: number | null): number | null {
  if (price == null) return null;
  const dSharesYi = (it.shares - it.prev_shares) / 1e8;
  return round2(dSharesYi * price);
}

/** 从 shares_history 按「N 个交易日」回看，算净申赎（亿元） */
function historyDelta(
  history: Record<string, Record<string, number>>,
  code: string,
  lookback: number,
  price: number | null
): number | null {
  if (!history || price == null) return null;
  const dates = Object.keys(history).sort();
  if (dates.length < 2) return null;
  const hasCode = dates.map(d => typeof history[d]?.[code] === "number");
  const lastIdx = hasCode.lastIndexOf(true);
  if (lastIdx < 0) return null;
  let baseIdx = lastIdx - Math.max(1, lookback);
  while (baseIdx >= 0 && !hasCode[baseIdx]) baseIdx--;
  if (baseIdx < 0) return null;
  const lastShares = history[dates[lastIdx]][code];
  const baseShares = history[dates[baseIdx]][code];
  return round2((lastShares - baseShares) * price);
}

function levelLabel(level: string): string {
  if (level === "strong") return "强（放量）";
  if (level === "weak") return "弱";
  if (level === "off") return "未上班";
  return "—";
}

function levelTitle(level: string): string {
  if (level === "strong") return "明显放量，疑似护盘";
  if (level === "weak") return "小幅放量，方向待确认";
  if (level === "off") return "没看出上班迹象";
  return "—";
}

function buildTrend(f: FunddbSnapshot): {
  dates: string[];
  values: (number | null)[];
} {
  const coreCodes = new Set(
    f.items
      .filter(i => (i.group || "").toLowerCase() === "core")
      .map(i => i.code)
  );
  const dates = Object.keys(f.shares_history || {}).sort();
  const out = { dates: [] as string[], values: [] as (number | null)[] };
  for (const d of dates) {
    const obj = f.shares_history[d] || {};
    let s = 0;
    let cnt = 0;
    coreCodes.forEach(c => {
      const v = obj[c];
      if (typeof v === "number") {
        s += v;
        cnt++;
      }
    });
    out.dates.push(fmtDate(d));
    out.values.push(cnt ? round2(s) : null);
  }
  return out;
}

/**
 * 合并两源为统一模型。
 * - funddb 成功 → 以它为骨架（24 只 / 汇金锚 / 规模），深市份额优先用 cony 的更新值；
 * - funddb 失败、cony 成功 → 降级为 cony 精简版（12 只，无汇金锚/规模）；
 * - 两源皆失败 → 抛错（页面显示错误态，不展示假数据）。
 */
export function buildUnified(
  funddb: FunddbSnapshot | null,
  cony: ConyBundle | null
): NtUnified {
  const hasF =
    !!funddb && Array.isArray(funddb.items) && funddb.items.length > 0;
  const hasC =
    !!cony &&
    !!cony.data &&
    Array.isArray(cony.data.rows) &&
    cony.data.rows.length > 0;
  if (!hasF && !hasC) throw new Error("两个数据源均不可用");

  const shareByCode = new Map<string, ConyShareRow>();
  if (hasC && Array.isArray(cony!.share?.rows)) {
    for (const r of cony!.share.rows) shareByCode.set(r.code, r);
  }

  const rows: NtEtfRow[] = [];
  if (hasF) {
    const f = funddb!;
    for (const it of f.items) {
      const cs = shareByCode.get(it.code);
      const isSZ = cs ? cs.exch === "SZ" : isSzCode(it.code);
      const price = numOrNull(it.price);
      const netBuy = numOrNull(it.subscr_net_yi) ?? deriveNet(it, price);
      rows.push({
        code: it.code,
        name: it.name,
        indexName: it.index || it.name,
        group: it.group || "",
        price,
        pct: numOrNull(it.pct),
        amountYi: numOrNull(it.amount_yi),
        sharesYi: isSZ && cs ? cs.shares : numOrNull(it.shares_yi),
        netBuyYi: netBuy,
        d1Yi: cs
          ? cs.f1
          : (historyDelta(f.shares_history, it.code, 1, price) ?? netBuy),
        d5Yi: cs ? cs.f5 : historyDelta(f.shares_history, it.code, 5, price),
        d20Yi: cs ? cs.f20 : historyDelta(f.shares_history, it.code, 20, price),
        huijinYi: numOrNull(it.huijin_yi),
        mktcapYi: numOrNull(it.mktcap_yi),
        avg20Yi: numOrNull(it.avg20_yi),
        tailRatio: numOrNull(it.tail_ratio),
        shareFresh: !(isSZ && !cs)
      });
    }
  } else if (hasC) {
    for (const r of cony!.data.rows) {
      const cs = shareByCode.get(r.code);
      rows.push({
        code: r.code,
        name: r.name,
        indexName: r.group || r.name,
        group: "",
        price: numOrNull(r.price),
        pct: numOrNull(r.chg),
        amountYi: numOrNull(r.amt_yi),
        sharesYi: cs ? cs.shares : null,
        netBuyYi: numOrNull(r.net_yi),
        d1Yi: cs ? cs.f1 : null,
        d5Yi: cs ? cs.f5 : null,
        d20Yi: cs ? cs.f20 : null,
        huijinYi: null,
        mktcapYi: null,
        avg20Yi: numOrNull(r.base_yi),
        tailRatio: null,
        shareFresh: true
      });
    }
  }

  let signal: NtSignal | null = null;
  if (hasC) {
    const c = cony!.data;
    signal = {
      level: c.conclusion?.level || "",
      levelLabel: levelLabel(c.conclusion?.level || ""),
      ratio: numOrNull(c.summary?.ratio),
      title: c.conclusion?.title || "—",
      desc: c.conclusion?.desc || "",
      amtYi: numOrNull(c.summary?.amt_yi),
      netYi: numOrNull(c.summary?.net_yi),
      source: "cony"
    };
  } else if (hasF) {
    const f = funddb!;
    const amt = sumBy(f.items, it => it.amount_yi);
    const base = sumBy(f.items, it => it.avg20_yi);
    const net = sumBy(f.items, it => it.subscr_net_yi);
    const ratio =
      base != null && base > 0 && amt != null ? round2(amt / base) : null;
    const level =
      ratio == null
        ? ""
        : ratio >= 2
          ? "strong"
          : ratio >= 1.25
            ? "weak"
            : "off";
    signal = {
      level,
      levelLabel: levelLabel(level),
      ratio,
      title: levelTitle(level),
      desc: "基于当日成交额与近20日均额推算（funddb 口径）",
      amtYi: amt,
      netYi: net,
      source: "funddb"
    };
  }

  let windows: NtWindows | null = null;
  if (hasC && cony!.share?.windows) {
    windows = {
      d1: numOrNull(cony!.share.windows.d1),
      d5: numOrNull(cony!.share.windows.d5),
      d20: numOrNull(cony!.share.windows.d20)
    };
  } else if (rows.length) {
    windows = {
      d1: sumBy(rows, r => r.d1Yi),
      d5: sumBy(rows, r => r.d5Yi),
      d20: sumBy(rows, r => r.d20Yi)
    };
  }

  const backtest: NtBacktest | null = hasC
    ? {
        period: cony!.backtest.period || "",
        method: cony!.backtest.method || "",
        source: "cony",
        results: Array.isArray(cony!.backtest.results)
          ? cony!.backtest.results
          : []
      }
    : null;

  const trend = hasF ? buildTrend(funddb!) : { dates: [], values: [] };

  return {
    asOf: hasF ? fmtDate(funddb!.trade_date) : cony?.data?.date || "",
    shareDate: hasF
      ? fmtDate(funddb!.latest_share_date)
      : cony?.share?.asof || "",
    generatedAt: hasF ? funddb!.generated_at || "" : cony?.data?.updated || "",
    rows,
    signal,
    windows,
    backtest,
    trend,
    sourceStatus: {
      funddb: hasF ? "ok" : "fail",
      cony: hasC ? "ok" : "fail",
      fundfof: "fail"
    },
    degraded: !hasF,
    note: hasF ? funddb!.shares_note || "" : cony?.share?.note || "",
    fundfof: null
  };
}
