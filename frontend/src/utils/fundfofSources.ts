// frontend/src/utils/fundfofSources.ts
//
// 第三源：fundfof「汪汪队跟踪」宽基申赎监控台（公开直调，不写后端、不落库）。
//
// GET /ext-fundfof/api/market/national-team/dashboard（同源转发）
//   · 直连 https://www.fundfof.com/api/market/national-team/dashboard 曾可行（ACAO:*），
//     但上游 openresty 后来重复注入两个 Access-Control-Allow-Origin 头（'*, *'），
//     浏览器 CORS 校验直接拒绝（net::ERR_FAILED）。故改走同源转发，与 /ext-cony 同款：
//     dev 期 vite proxy、生产由根 vercel.json rewrite 承接（纯转发、不写后端、不落库）。
//   · 无需鉴权；T+1 收盘后生成。
//   · 服务端已算好 956 交易日全历史 z-score / 综合指数 / 锚点，前端只做展示切片，
//     不在前端重算统计（判据唯一的纪律：算一次，别处只读）。
//
// 归一化到 `NtFundfofDashboard`，失败由编排层 Promise.allSettled 隔离，
// 不影响 funddb / cony 两源（第三源是增强层、非依赖层）。

import type {
  NtFundfofAnomaly,
  NtFundfofDashboard,
  NtFundfofDaySlice
} from "@/types/nationalTeam";

/** 可由环境变量覆盖，便于测试 / 自建代理；默认走同源转发（绕开上游坏掉的 CORS） */
const FUNDOF_DASHBOARD_URL =
  (import.meta.env?.VITE_FUNDOF_DASHBOARD_URL as string | undefined) ||
  "/ext-fundfof/api/market/national-team/dashboard";

async function fetchWithTimeout(
  url: string,
  timeoutMs: number
): Promise<Response> {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    return await fetch(url, {
      signal: ctrl.signal,
      headers: { Accept: "application/json" }
    });
  } finally {
    clearTimeout(timer);
  }
}

/** 拉取并校验 dashboard 契约；结构不对即抛错，交给编排层降级 */
export async function fetchFundfofDashboard(): Promise<NtFundfofDashboard> {
  const res = await fetchWithTimeout(FUNDOF_DASHBOARD_URL, 20000);
  if (!res.ok) throw new Error(`fundfof dashboard HTTP ${res.status}`);
  const payload = (await res.json()) as {
    success?: boolean;
    data?: NtFundfofDashboard;
    message?: string;
  };
  if (!payload?.success || !payload?.data) {
    throw new Error(payload?.message || "fundfof dashboard 返回空数据");
  }
  const d = payload.data;
  if (
    !Array.isArray(d.dates) ||
    !d.dates.length ||
    !d.series ||
    !Array.isArray(d.categories) ||
    !Array.isArray(d.composite)
  ) {
    throw new Error("fundfof dashboard 契约不符");
  }
  return d;
}

function num(v: unknown): number | null {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

/**
 * 取某一回放日的切片（时间机器联动的核心）。
 * 纯函数：给定 dashboard + 下标，产出该日 7 类信号灯 + 综合指数。
 */
export function sliceDay(
  d: NtFundfofDashboard,
  idx: number
): NtFundfofDaySlice | null {
  if (!d || idx < 0 || idx >= d.dates.length) return null;
  const cats = d.categories.map(c => {
    const s = d.series[c.id];
    return {
      id: c.id,
      name: c.name,
      isWatch: !!c.is_watch,
      z: s ? num(s.z?.[idx]) : null,
      inflowYi: s ? num(s.inflow_yi?.[idx]) : null,
      streak: s ? num(s.streak?.[idx]) : null,
      resonance: s?.resonance?.[idx] || "",
      nBuy: s ? num(s.n_buy?.[idx]) : null,
      nSell: s ? num(s.n_sell?.[idx]) : null
    };
  });
  return {
    idx,
    date: d.dates[idx],
    composite: num(d.composite[idx]),
    categories: cats
  };
}

/** |z| 分级：正常(<2) / 关注(2~3) / 异动(3~6) / 极端(≥6) */
export function zLevel(
  z: number | null
): "normal" | "watch" | "anomaly" | "extreme" {
  const a = z == null ? 0 : Math.abs(z);
  if (a >= 6) return "extreme";
  if (a >= 3) return "anomaly";
  if (a >= 2) return "watch";
  return "normal";
}

/** 综合指数文案（0-100，50 中性） */
export function compositeLabel(v: number | null): string {
  if (v == null) return "—";
  if (v >= 65) return "强申购";
  if (v > 50) return "偏申购";
  if (v === 50) return "中性";
  if (v > 35) return "偏赎回";
  return "强赎回";
}

/**
 * 由全历史 series 归并历史异动事件（相邻 ≤3 交易日同向、|z|≥3 合并）。
 * 只做展示派生，不改任何统计判据（z 值直接读服务端结果）。
 */
export function deriveAnomalies(
  d: NtFundfofDashboard,
  limit = 60
): NtFundfofAnomaly[] {
  const out: NtFundfofAnomaly[] = [];
  if (!d?.series || !d?.dates) return out;
  for (const c of d.categories) {
    const s = d.series[c.id];
    if (!s) continue;
    const zs = s.z || [];
    const flows = s.inflow_yi || [];
    const vols = s.to_x20 || [];
    type Run = {
      start: number;
      end: number;
      dir: "buy" | "sell";
      peak: number;
    };
    let run: Run | null = null;
    const flush = () => {
      if (!run) return;
      let sum = 0;
      let vol = 0;
      let volN = 0;
      for (let i = run.start; i <= run.end; i++) {
        sum += num(flows[i]) || 0;
        const v = num(vols[i]);
        if (v != null) {
          vol = Math.max(vol, v);
          volN++;
        }
      }
      const anchor = (d.anchors || []).find(
        a => d.dates[run!.end] >= a.start && d.dates[run!.end] <= a.end
      );
      out.push({
        start: d.dates[run.start],
        end: d.dates[run.end],
        category: c.name,
        categoryId: c.id,
        direction: run.dir,
        peakZ: run.peak,
        days: run.end - run.start + 1,
        cumYi: Math.round(sum * 100) / 100,
        volX: volN ? Math.round(vol * 100) / 100 : 0,
        anchor: anchor?.id || ""
      });
      run = null;
    };
    for (let i = 0; i < d.dates.length; i++) {
      const z = num(zs[i]);
      const dir: "buy" | "sell" | null =
        z != null && Math.abs(z) >= 3 ? (z > 0 ? "buy" : "sell") : null;
      if (!dir) {
        flush();
        continue;
      }
      if (run && run.dir === dir && i - run.end <= 3) {
        run.end = i;
        run.peak = Math.max(run.peak, Math.abs(z!));
      } else {
        flush();
        run = { start: i, end: i, dir, peak: Math.abs(z!) };
      }
    }
    flush();
  }
  return out.sort((a, b) => b.end.localeCompare(a.end)).slice(0, limit);
}
