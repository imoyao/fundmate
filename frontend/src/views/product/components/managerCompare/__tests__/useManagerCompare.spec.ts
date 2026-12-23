/**
 * 经理对比状态机（#1945）：切换经理后的取数时机。
 *
 * 两条「摆着旧数据不说」的形态钉死：
 * 1. 已有对比结果时增删经理 → 必须重取（否则屏幕上是不存在的那份组合）；
 * 2. 删到只剩 1 位 → 清空结果，不留「1 位经理的对比」。
 */
import { describe, expect, it, vi, beforeEach } from "vitest";

const requestMock = vi.hoisted(() => vi.fn());
vi.mock("@/utils/http", () => ({
  http: { request: requestMock }
}));
vi.mock("@/api/products/managerCompare", () => ({
  getManagerCompare: (params: { mgr_codes: string }) =>
    requestMock("get", "/api/products/manager-compare/", { params })
}));

import { useManagerCompare } from "../useManagerCompare";

function payload(codes: string[]) {
  return {
    data: {
      managers: codes.map(code => ({ mgr_code: code, name: code })),
      overlaps: [],
      same_type: false,
      comparison_basis: "percentile",
      metric_directions: {},
      caveats: [],
      source: "test",
      disclaimer: "客观参考，非投资建议"
    }
  };
}

describe("useManagerCompare", () => {
  beforeEach(() => {
    requestMock.mockReset();
    requestMock.mockImplementation(
      (_m: string, _u: string, cfg: { params: { mgr_codes: string } }) =>
        Promise.resolve(payload(cfg.params.mgr_codes.split(",")))
    );
  });

  it("初始只有当前经理：不发请求，ready=false", () => {
    const cmp = useManagerCompare("abc123");
    expect(cmp.codes.value).toEqual(["abc123"]);
    expect(cmp.ready.value).toBe(false);
  });

  it("补齐第 2 位后 load 才发请求，参数是逗号分隔的裸码", async () => {
    const cmp = useManagerCompare("abc123");
    cmp.toggle("DEF456");
    expect(cmp.ready.value).toBe(true);
    await cmp.load();
    expect(requestMock).toHaveBeenCalledWith(
      "get",
      "/api/products/manager-compare/",
      {
        params: { mgr_codes: "abc123,def456" }
      }
    );
    expect(cmp.data.value?.managers).toHaveLength(2);
  });

  it("已有结果时增删经理会重取（不摆旧组合的数值）", async () => {
    const cmp = useManagerCompare("abc123");
    cmp.toggle("def456");
    await cmp.load();
    const callsAfterLoad = requestMock.mock.calls.length;
    cmp.toggle("ghi789");
    await Promise.resolve();
    expect(requestMock.mock.calls.length).toBe(callsAfterLoad + 1);
  });

  it("删到只剩 1 位时清空结果（不留 1 位经理的对比）", async () => {
    const cmp = useManagerCompare("abc123");
    cmp.toggle("def456");
    await cmp.load();
    expect(cmp.data.value).not.toBeNull();
    cmp.toggle("def456");
    expect(cmp.codes.value).toEqual(["abc123"]);
    expect(cmp.data.value).toBeNull();
  });

  it("接口失败进 failed 且不保留半份数据", async () => {
    requestMock.mockRejectedValue(new Error("boom"));
    const cmp = useManagerCompare("abc123");
    cmp.toggle("def456");
    await cmp.load();
    expect(cmp.failed.value).toBe(true);
    expect(cmp.data.value).toBeNull();
  });

  it("toggle 返回的提示（超上限）原样透出", () => {
    const cmp = useManagerCompare("a");
    cmp.toggle("b");
    cmp.toggle("c");
    cmp.toggle("d");
    cmp.toggle("e");
    expect(cmp.codes.value).toHaveLength(4);
    expect(cmp.hint.value).toContain("4");
  });

  it("contains 归一大小写", () => {
    const cmp = useManagerCompare("ABC123");
    expect(cmp.contains("ABC123")).toBe(true);
  });
});
