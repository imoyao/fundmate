/**
 * 对账工作台「选中项 / 筛选」URL 持久化（#3866）。
 *
 * 钉四件事：
 * 1. 编解码往返（默认值不写 URL、非法值回落默认、未知键保留、重复键取首值）；
 * 2. 写地址栏只能走 `history.replaceState` —— 一旦有人换成 `router.replace`，
 *    布局层 `:key="fullPath"` 会让整页重建、重跑全部 loader（#2706）；
 * 3. 判据自己咬得住历史写法（否则是「永远绿」的假守卫）；
 * 4. 恢复逻辑只读一次 query，不做 `route.query` 双向 watch（replaceState 后
 *    `route.query` 不同步，双向 watch 会静默失效）。
 */
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

import {
  decodeWorkbenchQuery,
  encodeWorkbenchQuery,
  sameWorkbenchQuery,
  WORKBENCH_QUERY_KEYS,
  type WorkbenchQueryState
} from "../workbenchQuery";
import { DEFAULT_QUEUE_FILTER } from "../reconQueue";

function baseState(
  over: Partial<WorkbenchQueryState> = {}
): WorkbenchQueryState {
  return {
    filter: { ...DEFAULT_QUEUE_FILTER },
    item: null,
    stage: null,
    ...over
  };
}

describe("decodeWorkbenchQuery：URL → 筛选与选中项", () => {
  it("空 query 回落默认（默认态不在地址栏留垃圾）", () => {
    const r = decodeWorkbenchQuery({});
    expect(r.filter).toEqual(DEFAULT_QUEUE_FILTER);
    expect(r.item).toBeNull();
    expect(r.stage).toBeNull();
  });

  it("合法值逐键还原", () => {
    const r = decodeWorkbenchQuery({
      task: "repair",
      segment: "judge",
      keyword: "茅台",
      batch: "7",
      item: "disc-9",
      stage: "unowned"
    });
    expect(r.filter).toEqual({
      task: "repair",
      segment: "judge",
      keyword: "茅台",
      batchId: 7
    });
    expect(r.item).toBe("disc-9");
    expect(r.stage).toBe("unowned");
  });

  it("非法值回落默认，不把脏状态带进页面", () => {
    const r = decodeWorkbenchQuery({
      task: "bogus",
      segment: "bogus",
      batch: "0"
    });
    expect(r.filter.task).toBe(DEFAULT_QUEUE_FILTER.task);
    expect(r.filter.segment).toBe(DEFAULT_QUEUE_FILTER.segment);
    expect(r.filter.batchId).toBe(DEFAULT_QUEUE_FILTER.batchId);
  });

  it("重复键（数组）取首值：?segment=judge&segment=ready → judge", () => {
    const r = decodeWorkbenchQuery({ segment: ["judge", "ready"] });
    expect(r.filter.segment).toBe("judge");
  });

  it("非正整数 batch 不生效（0 / 负数 / NaN 都回落 all）", () => {
    for (const bad of ["0", "-3", "abc", "1.5"]) {
      expect(decodeWorkbenchQuery({ batch: bad }).filter.batchId).toBe("all");
    }
  });
});

describe("encodeWorkbenchQuery：状态 → query", () => {
  it("默认值不写进 URL", () => {
    expect(encodeWorkbenchQuery(baseState())).toEqual({});
  });

  it("非默认筛选与选中项都写进去", () => {
    const q = encodeWorkbenchQuery(
      baseState({
        filter: {
          task: "supplement",
          segment: "done",
          keyword: "税",
          batchId: 3
        },
        item: "tax-600519-2026",
        stage: "reattach"
      })
    );
    expect(q).toEqual({
      task: "supplement",
      segment: "done",
      keyword: "税",
      batch: "3",
      item: "tax-600519-2026",
      stage: "reattach"
    });
  });

  it("未知 query 原样保留（不吞来源 / 埋点参数）", () => {
    const q = encodeWorkbenchQuery(baseState({ item: "disc-1" }), {
      domain: "F",
      from: "banner"
    });
    expect(q.domain).toBe("F");
    expect(q.from).toBe("banner");
    expect(q.item).toBe("disc-1");
  });

  it("自己管理的键先清干净再写（清掉筛选后地址栏不留旧值）", () => {
    const q = encodeWorkbenchQuery(baseState(), {
      segment: "judge",
      keyword: "旧词",
      batch: "5",
      item: "disc-1"
    });
    for (const key of WORKBENCH_QUERY_KEYS) {
      expect(q[key]).toBeUndefined();
    }
  });

  it("往返一致：encode(decode(q)) 与原 q 等价", () => {
    const q = {
      task: "verify",
      segment: "judge",
      keyword: "茅台",
      batch: "2",
      item: "disc-3",
      stage: "fill"
    };
    const restored = decodeWorkbenchQuery(q);
    const again = encodeWorkbenchQuery(
      { filter: restored.filter, item: restored.item, stage: restored.stage },
      { domain: "B" }
    );
    expect(again).toEqual({ ...q, domain: "B" });
  });
});

describe("sameWorkbenchQuery", () => {
  it("按值比较，顺序无关；数组取首值", () => {
    expect(sameWorkbenchQuery({ a: "1", b: "2" }, { b: "2", a: "1" })).toBe(
      true
    );
    expect(sameWorkbenchQuery({ a: ["1", "2"] }, { a: "1" })).toBe(true);
    expect(sameWorkbenchQuery({ a: "1" }, { a: "2" })).toBe(false);
    expect(sameWorkbenchQuery({ a: "1" }, {})).toBe(false);
  });
});

/* ─────────────── 源码契约：不许退回 router.replace（#2706） ─────────────── */

function stripComments(src: string): string {
  return src
    .replace(/<!--[\s\S]*?-->/g, "")
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/^\s*\/\/.*$/gm, "");
}

function readSource(relPath: string): string {
  return stripComments(readFileSync(new URL(relPath, import.meta.url), "utf8"));
}

/** 抽出所有 `router.replace(...)` / `router.push(...)` 的实参原文（按括号配对，避免截断嵌套对象） */
function routerCallArgs(src: string): string[] {
  const out: string[] = [];
  const re = /router\.(?:replace|push)\(/g;
  let m: RegExpExecArray | null;
  while ((m = re.exec(src)) !== null) {
    const start = m.index + m[0].length;
    let depth = 0;
    let i = start;
    for (; i < src.length; i += 1) {
      const ch = src[i];
      if (ch === "(" || ch === "{" || ch === "[") depth += 1;
      else if (ch === ")" || ch === "}" || ch === "]") {
        if (depth === 0) break;
        depth -= 1;
      }
    }
    out.push(src.slice(start, i));
  }
  return out;
}

/** 违规形态：不带 `path` / `name` 的 router 跳转（只改当前路由 query ⇒ 整页重挂载） */
function inPlaceQueryCalls(src: string): string[] {
  return routerCallArgs(src)
    .map(arg => arg.trim())
    .filter(arg => arg.startsWith("{"))
    .filter(arg => !/(?:^|[\s,{])(?:name|path)\s*:/.test(arg));
}

const actionsSource = readSource("../../composables/useWorkbenchActions.ts");

describe("写地址栏只走 history.replaceState（#2706 同根因）", () => {
  it("useWorkbenchActions 不得有只带 query 的 router.replace / push", () => {
    expect(inPlaceQueryCalls(actionsSource)).toEqual([]);
  });

  it("判据自己咬得住历史写法（否则是假守卫）", () => {
    expect(
      inPlaceQueryCalls("router.replace({ query: { ...route.query, item } });")
    ).toHaveLength(1);
    expect(
      inPlaceQueryCalls(
        'router.push({ name: "InvestmentImport", query: { ai: "1" } });'
      )
    ).toEqual([]);
  });

  it("写地址栏确实发生在 replaceState 上（不是 router）", () => {
    expect(actionsSource).toContain("history.replaceState");
    expect(actionsSource).toContain("encodeWorkbenchQuery");
    expect(actionsSource).toContain("decodeWorkbenchQuery");
  });

  it("恢复只读一次 query：没有 route.query 双向 watch", () => {
    // 只有 `?domain=` 既有入站寻址那一条 watch —— 它看的是 domain，不是本模块的键
    const watches: string[] =
      actionsSource.match(/watch\(\s*\n?\s*\(\) => route\.query[^)]*/g) ?? [];
    // 至少真找到那一条 `?domain=` watch —— 否则 `.every([])` 恒真，判据是空的
    expect(watches.length).toBeGreaterThanOrEqual(1);
    expect(watches.every(w => w.includes(".domain"))).toBe(true);
  });
});
