/**
 * `api/products` barrel 契约回归网（#2878 子域拆分）。
 *
 * 拆分把 21 个端点从单文件搬到 `api/products/*.ts`，`products.ts` 只留 `export *`。
 * 这类「纯搬运」最怕两件事：某个子域漏了转发（只 import 类型的调用方可能静默丢类型），
 * 以及搬动时顺手改了 URL / 入参形态。这里把四件事钉住：
 * 1. barrel 的运行时导出恰好是契约清单里的 54 个函数（拆分前 21 + 形态二 1 + #3719 任期 1 + #3724 自选体检 1 + #3854 指数条 2 + 经理评分 1 + 基金体检 Pro 化 1 + #4037 言行 1 + #4056 报告序列 1 + #1969 产品对比 1 + 对比走势增量 1 + #4148 经理判断层生成 1 + #4150 异步任务端点 2 + #4154 单文件 HTML 导出 1 + #1356 页内解读 1 + #4168 快照回看/对比/归档 6 + #4196 P6-3 深度证据复用 2 + #4197 P7 职业生涯身份与收益链 4；#1969 §10.4 下线内联经理横向对比后去掉 getManagerCompare），一个不多一个不少；
 * 2. 子域各自只认领本域函数（防止声明被搬错模块）；
 * 3. 十个类型仍能从公共入口取到（编译期判据，漏一条 re-export 即 typecheck 红）；
 * 4. 端点的 method / URL / params 逐条与契约一致（运行时判据）。
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

const { requestMock } = vi.hoisted(() => ({ requestMock: vi.fn() }));

vi.mock("@/utils/http", () => ({
  http: { request: requestMock }
}));

import * as products from "@/api/products";
import * as advisor from "@/api/products/advisor";
import * as bond from "@/api/products/bond";
import * as compare from "@/api/products/compare";
import * as fund from "@/api/products/fund";
import * as fundCheckup from "@/api/products/fundCheckup";
import * as fundEvidence from "@/api/products/fundEvidence";
import * as fundRisk from "@/api/products/fundRisk";
import * as industryProfile from "@/api/products/industryProfile";
import * as indices from "@/api/products/indices";
import * as manager from "@/api/products/manager";
import * as managerCareer from "@/api/products/managerCareer";
import * as managerDeep from "@/api/products/managerDeep";
import * as managerReport from "@/api/products/managerReport";
import * as managerTenure from "@/api/products/managerTenure";
import * as narrative from "@/api/products/narrative";
import * as pro from "@/api/products/pro";
import * as resolve from "@/api/products/resolve";
import * as stock from "@/api/products/stock";
import * as trend from "@/api/products/trend";
import type {
  AdvisorProfileResult,
  FundPerformanceResult,
  FundRiskRankingResult,
  IndexProfileResult,
  ManagerProfileResult,
  ProRiskResult,
  ProductResolveParams,
  StockProfileResult,
  TradeTimelineResult,
  TrendRange
} from "@/api/products";

type Fn = (...args: unknown[]) => unknown;

const runtimeFns = (mod: Record<string, unknown>): string[] =>
  Object.keys(mod)
    .filter(key => typeof mod[key] === "function")
    .sort();

/** 产品域契约函数导出（54 个，字典序；拆分前 21 + 形态二 1 + #3719 任期 1 + #3724 体检 1 + #3854 指数条 2 + 经理评分 1 + 基金体检 Pro 化 1 + #4037 言行 1 + #4056 报告序列 1 + #1969 产品对比 1 + 对比走势增量 1 + #4148 经理判断层生成 1 + #4150 异步任务端点 2 + #4154 单文件 HTML 导出 1 + #1356 页内解读 1 + #4168 快照回看/对比/归档 6 + #4196 P6-3 深度证据复用 2 + #4197 P7 职业生涯身份与收益链 4；下线 managerCompare 后去掉 getManagerCompare）。 */
const ALL_FUNCTIONS = [
  "archiveManagerReportSnapshotToIma",
  "compareManagerReportSnapshots",
  "confirmManagerCareerLink",
  "createManagerReportTask",
  "fetchEtfTracking",
  "fetchIndexCatalog",
  "fetchIndexEtfCompare",
  "fetchIndexQuotesBrief",
  "fetchIndexReturns",
  "fetchIndexSignals",
  "fetchIndexWeights",
  "fetchManagerReportHtml",
  "fetchManagerReportSnapshotHtml",
  "fetchManagerReportSnapshots",
  "fetchManagerReportVersions",
  "fetchProAllocation",
  "fetchProDiagnosis",
  "fetchProInsight",
  "fetchProRisk",
  "fetchProStatus",
  "generateManagerNarrative",
  "generateProductNarrative",
  "getAdvisorProfile",
  "getBondProfile",
  "getFundCheckup",
  "getFundEvidence",
  "getFundHoldingsDetail",
  "getFundPerformance",
  "getFundProfile",
  "getFundRiskRanking",
  "getFundRiskTypes",
  "getIndexProfile",
  "getIndustryProfile",
  "getManagerCareer",
  "getManagerCareerCandidates",
  "getManagerDeepAnalysis",
  "getManagerEvidence",
  "getManagerHoldings",
  "getManagerProfile",
  "getManagerReportSnapshot",
  "getManagerReportTask",
  "getManagerSayDo",
  "getManagerScore",
  "getManagerSeries",
  "getManagerTenures",
  "getProductCompare",
  "getProductCompareTrend",
  "getProductTrend",
  "getRelatedSymbols",
  "getStockFinancials",
  "getStockProfile",
  "getTradeTimeline",
  "rejectManagerCareerLink",
  "resolveProduct"
];

const SUBDOMAINS: Array<[string, unknown, string[]]> = [
  ["resolve", resolve, ["resolveProduct"]],
  ["bond", bond, ["getBondProfile"]],
  ["compare", compare, ["getProductCompare", "getProductCompareTrend"]],
  ["fundCheckup", fundCheckup, ["getFundCheckup"]],
  ["fundEvidence", fundEvidence, ["getFundEvidence", "getManagerEvidence"]],
  [
    "fund",
    fund,
    ["getFundHoldingsDetail", "getFundPerformance", "getFundProfile"]
  ],
  ["fundRisk", fundRisk, ["getFundRiskRanking", "getFundRiskTypes"]],
  [
    "indices",
    indices,
    [
      "fetchEtfTracking",
      "fetchIndexCatalog",
      "fetchIndexEtfCompare",
      "fetchIndexQuotesBrief",
      "fetchIndexReturns",
      "fetchIndexSignals",
      "fetchIndexWeights",
      "getIndexProfile"
    ]
  ],
  ["stock", stock, ["getStockFinancials", "getStockProfile"]],
  ["industryProfile", industryProfile, ["getIndustryProfile"]],
  [
    "manager",
    manager,
    ["getManagerHoldings", "getManagerProfile", "getManagerScore"]
  ],
  [
    "managerCareer",
    managerCareer,
    [
      "confirmManagerCareerLink",
      "getManagerCareer",
      "getManagerCareerCandidates",
      "rejectManagerCareerLink"
    ]
  ],
  ["managerDeep", managerDeep, ["getManagerDeepAnalysis", "getManagerSayDo"]],
  [
    "managerReport",
    managerReport,
    [
      "archiveManagerReportSnapshotToIma",
      "compareManagerReportSnapshots",
      "createManagerReportTask",
      "fetchManagerReportHtml",
      "fetchManagerReportSnapshotHtml",
      "fetchManagerReportSnapshots",
      "fetchManagerReportVersions",
      "generateManagerNarrative",
      "getManagerReportSnapshot",
      "getManagerReportTask",
      "getManagerSeries"
    ]
  ],
  ["managerTenure", managerTenure, ["getManagerTenures"]],
  ["narrative", narrative, ["generateProductNarrative"]],
  [
    "trend",
    trend,
    ["getProductTrend", "getRelatedSymbols", "getTradeTimeline"]
  ],
  ["advisor", advisor, ["getAdvisorProfile"]],
  [
    "pro",
    pro,
    [
      "fetchProAllocation",
      "fetchProDiagnosis",
      "fetchProInsight",
      "fetchProRisk",
      "fetchProStatus"
    ]
  ]
];

const SYMBOL = "000001";
const CODE = "000001";

type EndpointCase = {
  name: string;
  args: unknown[];
  /** `http.request` 的完整实参列表（拆分前实现逐条抄录） */
  expected: unknown[];
};

/**
 * 断言「method / URL / params」时用到的期望值。
 *
 * `config` 用于少数**显式放宽超时**的端点（如 `getManagerScore`：显式刷新要走同步上游
 * 约 12s，全局 10s 会在取到数据前掐断）。写在这里是为了让「调用形状变了」必须显式改
 * 这份契约，而不是被 `toHaveBeenCalledWith` 的宽松匹配静默放过。
 */
const call = (
  url: string,
  params?: unknown,
  config?: Record<string, unknown>
): unknown[] =>
  params === undefined
    ? ["get", url]
    : ["get", url, config === undefined ? { params } : { params, ...config }];

/** POST body 必须放在第三参数的 `data` 字段（#4148 经理判断层生成） */
const postCall = (url: string, data: unknown): unknown[] => [
  "post",
  url,
  { data }
];

const ENDPOINTS: EndpointCase[] = [
  {
    name: "fetchManagerReportSnapshots",
    args: [{ mgr_code: "M001" }],
    expected: call("/api/products/manager-report-snapshots/", {
      mgr_code: "M001"
    })
  },
  {
    name: "fetchManagerReportVersions",
    args: [{ mgr_code: "M001" }],
    expected: call("/api/products/manager-report-snapshots/versions/", {
      mgr_code: "M001"
    })
  },
  {
    name: "getManagerReportSnapshot",
    args: [7],
    expected: call("/api/products/manager-report-snapshots/7/")
  },
  {
    name: "fetchManagerReportSnapshotHtml",
    args: [7, true],
    expected: call(
      "/api/products/manager-report-snapshots/7/html/",
      { inline: true },
      { responseType: "blob" }
    )
  },
  {
    name: "compareManagerReportSnapshots",
    args: [7, 9],
    expected: call("/api/products/manager-report-snapshots/compare/", {
      left_id: 7,
      right_id: 9
    })
  },
  {
    name: "archiveManagerReportSnapshotToIma",
    args: [7, true],
    expected: postCall(
      "/api/products/manager-report-snapshots/7/archive-ima/",
      {
        sync_opt_in: true
      }
    )
  },
  {
    name: "generateManagerNarrative",
    args: [{ mgr_code: "M001", audience: "public" }],
    expected: postCall("/api/products/manager-narrative/", {
      mgr_code: "M001",
      audience: "public"
    })
  },
  {
    name: "createManagerReportTask",
    args: [{ mgr_code: "M001", audience: "public" }],
    expected: postCall("/api/products/manager-report-tasks/", {
      mgr_code: "M001",
      audience: "public"
    })
  },
  {
    name: "getManagerReportTask",
    args: [{ task_id: 7 }],
    expected: call("/api/products/manager-report-tasks/", { task_id: 7 })
  },
  {
    name: "fetchManagerReportHtml",
    args: [{ mgr_code: "M001", audience: "public", inline: true }],
    expected: call(
      "/api/products/manager-report-html/",
      { mgr_code: "M001", audience: "public", inline: true },
      { responseType: "blob" }
    )
  },
  {
    name: "resolveProduct",
    args: [{ symbol: SYMBOL }],
    expected: call("/api/products/resolve/", { symbol: SYMBOL })
  },
  {
    name: "getFundProfile",
    args: [CODE],
    expected: call("/api/products/fund-profile/", { code: CODE })
  },
  {
    name: "getIndexProfile",
    args: [SYMBOL],
    expected: call("/api/products/index-profile/", { symbol: SYMBOL })
  },
  {
    name: "getIndustryProfile",
    args: [{ symbol: SYMBOL, asset_type: "stock" }],
    expected: call("/api/products/industry-profile/", {
      symbol: SYMBOL,
      asset_type: "stock"
    })
  },
  {
    name: "fetchIndexReturns",
    args: [SYMBOL],
    expected: call("/api/products/index-returns/", { symbol: SYMBOL })
  },
  {
    name: "fetchIndexWeights",
    args: [SYMBOL],
    expected: call("/api/products/index-weights/", { symbol: SYMBOL })
  },
  {
    name: "fetchIndexEtfCompare",
    args: [SYMBOL],
    expected: call("/api/products/index-etf-compare/", { symbol: SYMBOL })
  },
  {
    name: "fetchIndexSignals",
    args: [SYMBOL],
    expected: call("/api/products/index-signals/", { symbol: SYMBOL })
  },
  {
    name: "fetchEtfTracking",
    args: [SYMBOL],
    expected: call("/api/products/etf-tracking/", { symbol: SYMBOL })
  },
  {
    name: "getFundPerformance",
    args: [CODE],
    expected: call("/api/products/fund-performance/", { code: CODE })
  },
  {
    name: "getFundHoldingsDetail",
    args: [CODE],
    expected: call("/api/products/fund-holdings-detail/", { code: CODE })
  },

  {
    name: "getStockProfile",
    args: [{ symbol: SYMBOL }],
    expected: call("/api/products/stock-profile/", { symbol: SYMBOL })
  },
  {
    name: "getStockFinancials",
    args: [{ codes: SYMBOL }],
    expected: call("/api/stocks/financials/", { codes: SYMBOL })
  },
  {
    name: "getBondProfile",
    args: [SYMBOL],
    expected: call("/api/products/bond-profile/", { symbol: SYMBOL })
  },
  {
    name: "getManagerProfile",
    args: [{ mgr_code: "M001" }],
    expected: call("/api/products/manager-profile/", { mgr_code: "M001" })
  },
  {
    name: "getManagerHoldings",
    args: [{ mgr_code: "M001" }],
    expected: call("/api/products/manager-holdings/", { mgr_code: "M001" })
  },
  {
    name: "getManagerScore",
    args: [{ mgr_code: "M001" }],
    expected: call(
      "/api/products/manager-score/",
      { mgr_code: "M001" },
      { timeout: 60000 }
    )
  },
  {
    name: "getManagerDeepAnalysis",
    args: [{ mgr_code: "M001", refresh: true }],
    expected: call("/api/products/manager-deep-analysis/", {
      mgr_code: "M001",
      refresh: true
    })
  },
  {
    name: "getManagerSayDo",
    args: [{ mgr_code: "M001" }],
    expected: call("/api/products/manager-say-do/", { mgr_code: "M001" })
  },
  {
    name: "getManagerSeries",
    args: [{ mgr_code: "M001", legs: "core,satellite" }],
    expected: call("/api/products/manager-series/", {
      mgr_code: "M001",
      legs: "core,satellite"
    })
  },
  {
    name: "getManagerTenures",
    args: [{ symbol: SYMBOL }],
    expected: call("/api/products/manager-tenures/", { symbol: SYMBOL })
  },
  {
    name: "getRelatedSymbols",
    args: [{ symbol: SYMBOL }],
    expected: call("/api/products/related-symbols/", { symbol: SYMBOL })
  },
  {
    name: "getProductTrend",
    args: [{ symbol: SYMBOL, range: "1M" }],
    expected: call("/api/products/trend/", { symbol: SYMBOL, range: "1M" })
  },
  {
    name: "getTradeTimeline",
    args: [{ symbol: SYMBOL }],
    expected: call("/api/products/trade-timeline/", { symbol: SYMBOL })
  },
  {
    name: "getAdvisorProfile",
    args: [{ code: CODE }],
    expected: call("/api/products/advisor-profile/", { code: CODE })
  },
  {
    name: "getFundRiskTypes",
    args: [],
    expected: call("/api/products/fund-risk-types/")
  },
  {
    name: "getFundRiskRanking",
    args: [{ fund_type_id: 1, metric: "sharpe" }],
    expected: call("/api/products/fund-risk-ranking/", {
      fund_type_id: 1,
      metric: "sharpe"
    })
  },
  {
    name: "fetchProDiagnosis",
    args: [SYMBOL],
    expected: call("/api/products/pro-diagnosis/", { symbol: SYMBOL })
  },
  {
    name: "fetchProStatus",
    args: [SYMBOL, null],
    expected: call("/api/products/pro/", {
      symbol: SYMBOL,
      asset_type: undefined
    })
  },
  {
    name: "fetchProInsight",
    args: [SYMBOL, null],
    expected: call("/api/products/pro-insight/", {
      symbol: SYMBOL,
      asset_type: undefined
    })
  },
  {
    name: "fetchProRisk",
    args: [SYMBOL, null],
    expected: call("/api/products/pro-risk/", {
      symbol: SYMBOL,
      asset_type: undefined
    })
  },
  {
    name: "fetchProAllocation",
    args: [SYMBOL, null],
    expected: call("/api/products/pro-allocation/", {
      symbol: SYMBOL,
      asset_type: undefined
    })
  },
  {
    name: "getProductCompare",
    args: [{ type: "fund", symbols: ["021179", "017960"], range: "1Y" }],
    expected: call("/api/products/compare/", {
      type: "fund",
      symbols: ["021179", "017960"],
      range: "1Y"
    })
  },
  {
    name: "getProductCompareTrend",
    args: [{ type: "fund", symbols: ["021179", "017960"], range: "3Y" }],
    expected: call("/api/products/compare/trend/", {
      type: "fund",
      symbols: ["021179", "017960"],
      range: "3Y"
    })
  },
  {
    name: "generateProductNarrative",
    args: [{ symbol: SYMBOL, asset_type: "fund" }],
    expected: [
      "post",
      "/api/products/narrative/",
      { data: { symbol: SYMBOL, asset_type: "fund" } }
    ]
  },
  {
    name: "getFundEvidence",
    args: [SYMBOL],
    expected: [
      "get",
      "/api/products/fund-evidence/",
      { params: { code: SYMBOL } }
    ]
  },
  {
    name: "getManagerEvidence",
    args: ["000001"],
    expected: [
      "get",
      "/api/products/manager-evidence/",
      { params: { mgr_code: "000001" } }
    ]
  },
  {
    name: "getManagerCareer",
    args: ["M001", "5y", true],
    expected: call("/api/products/manager-career/", {
      mgr_code: "M001",
      window: "5y",
      include_history: true
    })
  },
  {
    name: "getManagerCareerCandidates",
    args: ["吴昊", "pending"],
    expected: call("/api/products/manager-career/candidates/", {
      name: "吴昊",
      status: "pending"
    })
  },
  {
    name: "confirmManagerCareerLink",
    args: [{ candidate_id: 7, note: "公开履历核实" }],
    expected: postCall("/api/products/manager-career/confirm/", {
      candidate_id: 7,
      note: "公开履历核实"
    })
  },
  {
    name: "rejectManagerCareerLink",
    args: [{ group_key: "吴昊|M1,M2", note: "不同自然人" }],
    expected: postCall("/api/products/manager-career/reject/", {
      group_key: "吴昊|M1,M2",
      note: "不同自然人"
    })
  }
];

describe("api/products barrel（#2878）", () => {
  beforeEach(() => {
    requestMock.mockReset();
  });

  it("运行时导出恰好是契约里的 54 个函数", () => {
    expect(runtimeFns(products as unknown as Record<string, unknown>)).toEqual(
      ALL_FUNCTIONS
    );
  });

  it("十九个子域各自只认领本域函数，合计仍是 54 个", () => {
    const flat: string[] = [];
    for (const [, mod, expected] of SUBDOMAINS) {
      expect(runtimeFns(mod as Record<string, unknown>)).toEqual(expected);
      flat.push(...expected);
    }
    expect(flat.sort()).toEqual(ALL_FUNCTIONS);
  });

  it("类型仍能从公共入口取到（编译期判据）", () => {
    // 十个类型来自九个不同子域；任一条 `export *` 漏写，typecheck 即失败。
    type Sample = [
      ProductResolveParams,
      FundPerformanceResult,
      FundRiskRankingResult,
      IndexProfileResult,
      StockProfileResult,
      ManagerProfileResult,
      TradeTimelineResult,
      TrendRange,
      AdvisorProfileResult,
      ProRiskResult
    ];
    const arity: Sample["length"] = 10;
    expect(arity).toBe(10);
  });

  it.each(ENDPOINTS)(
    "$name 的 method / URL / params 未变",
    ({ name, args, expected }) => {
      const fn = (products as unknown as Record<string, Fn>)[name];
      expect(typeof fn).toBe("function");
      fn(...args);
      expect(requestMock).toHaveBeenCalledWith(...expected);
    }
  );

  it("Pro 端点把 assetType 原样映射为 asset_type", () => {
    (products as unknown as Record<string, Fn>).fetchProStatus(SYMBOL, "fund");
    expect(requestMock).toHaveBeenCalledWith("get", "/api/products/pro/", {
      params: { symbol: SYMBOL, asset_type: "fund" }
    });
  });
});
