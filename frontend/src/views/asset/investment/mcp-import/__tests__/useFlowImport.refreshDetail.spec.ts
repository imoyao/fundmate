// 手动重拉单笔详情的回归网（#3694）。
//
// 判据不是「按钮能点」，而是：成功才重跑预览（让映射/判重/key 与缓存一致），
// 失败只提示不刷新（保留原负缓存语义）；重跑预览时用户的勾选/筛选/页码不丢。
// 与 useFlowPreviewTask.spec.ts 同款：vitest node 环境，依赖全部 vi.mock。

import { beforeEach, describe, expect, it, vi } from "vitest";
import { ref } from "vue";

const mocks = vi.hoisted(() => ({
  refreshMcpFlowDetail: vi.fn(),
  commitMcpFlows: vi.fn(),
  fetchMcpFlowOptions: vi.fn(),
  ElMessage: { success: vi.fn(), warning: vi.fn(), error: vi.fn() },
  run: vi.fn()
}));

vi.mock("element-plus", () => ({ ElMessage: mocks.ElMessage }));
vi.mock("@/api/mcp", () => ({
  refreshMcpFlowDetail: mocks.refreshMcpFlowDetail,
  commitMcpFlows: mocks.commitMcpFlows,
  fetchMcpFlowOptions: mocks.fetchMcpFlowOptions
}));
vi.mock("../composables/useFlowPreviewTask", () => ({
  useFlowPreviewTask: () => ({
    run: mocks.run,
    stop: vi.fn(),
    taskId: ref(0),
    done: ref(0),
    total: ref(0)
  })
}));

import { useFlowImport } from "../composables/useFlowImport";
import type { KeyedFlowRow } from "../mcpFlowTypes";

const TARGET = {
  provider: "ttfund",
  account: { group: "fund_key", id: "80381665" },
  accountName: "天天基金",
  ledgerId: 12
};

const ERROR_ROW = {
  _key: "3:",
  trade_date: "2026-12-16",
  type: "fund",
  symbol: "000001",
  name: "测试基金",
  op_type: "",
  quantity: 0,
  price: 0,
  amount: 0,
  fee: 0,
  account_name: "天天基金",
  ledger_id: 12,
  import_hash: "",
  source: "tiantian_fund",
  is_duplicate: false,
  error: "天天基金查询太频繁，请稍后重试",
  raw: { tradeId: "rt1", tradeType: "fund", tradeTime: "2026-12-16" }
} as KeyedFlowRow;

const PREVIEW = {
  mode: "history" as const,
  provider: "ttfund",
  account: TARGET.account,
  ledger: { id: 12, name: "测试账本" },
  ledger_empty: false,
  as_of: "2026-12-16",
  counts: { total: 2, new: 1, duplicate: 1, error: 0 },
  rows: [
    { ...ERROR_ROW, error: null, import_hash: "rt1", quantity: 100 },
    {
      ...ERROR_ROW,
      _key: "1:dup1",
      error: null,
      import_hash: "dup1",
      is_duplicate: true
    }
  ]
};

function makeFlow() {
  const target = ref<typeof TARGET | null>(TARGET);
  return useFlowImport(() => target.value);
}

beforeEach(() => {
  mocks.refreshMcpFlowDetail.mockReset();
  mocks.commitMcpFlows.mockReset();
  mocks.fetchMcpFlowOptions.mockReset();
  mocks.run.mockReset();
  mocks.ElMessage.success.mockReset();
  mocks.ElMessage.warning.mockReset();
  mocks.ElMessage.error.mockReset();
  mocks.fetchMcpFlowOptions.mockResolvedValue({
    data: { default_mode: "history", modes: ["history"] }
  });
});

describe("useFlowImport.refreshDetail", () => {
  it("成功：重跑预览后按新行重算勾选（修好的行默认勾上），保留手动勾选与视图位置", async () => {
    mocks.refreshMcpFlowDetail.mockResolvedValue({
      data: { detail: { tradeId: "rt1" }, error: "" }
    });
    mocks.run.mockResolvedValue(PREVIEW);

    const flow = makeFlow();
    // 用户此前手动勾了一笔「本地已有」；另有已失效的旧 key 应被丢弃
    flow.checked.value = new Set(["1:dup1", "stale:key"]);
    flow.viewFilter.value = "error";
    flow.page.value = 3;

    const result = await flow.refreshDetail(ERROR_ROW);

    expect(result.ok).toBe(true);
    expect(mocks.refreshMcpFlowDetail).toHaveBeenCalledWith(
      "ttfund",
      ERROR_ROW.raw
    );
    expect(mocks.run).toHaveBeenCalledTimes(1);
    expect(flow.preview.value).toEqual(PREVIEW);
    // 新行的 key 是 index:import_hash；修好的新增行 0:rt1 默认勾上，
    // 手动勾的本地已有 1:dup1 保留，失效的 stale:key 丢弃
    expect([...flow.checked.value].sort()).toEqual(["0:rt1", "1:dup1"]);
    expect(flow.viewFilter.value).toBe("error");
    expect(flow.page.value).toBe(3);
    expect(flow.refreshingKey.value).toBe("");
    expect(flow.refreshedKey.value).toBe(ERROR_ROW._key);
    expect(mocks.ElMessage.success).toHaveBeenCalledTimes(1);
  });

  it("业务失败：只提示不重跑预览，不覆盖缓存", async () => {
    mocks.refreshMcpFlowDetail.mockResolvedValue({
      data: { detail: null, error: "天天基金查询太频繁，请稍后重试" }
    });

    const flow = makeFlow();
    const result = await flow.refreshDetail(ERROR_ROW);

    expect(result.ok).toBe(false);
    expect(result.message).toContain("太频繁");
    expect(mocks.run).not.toHaveBeenCalled();
    expect(flow.preview.value).toBeNull();
    expect(mocks.ElMessage.warning).toHaveBeenCalledTimes(1);
    expect(flow.refreshingKey.value).toBe("");
  });

  it("没有交易号 / 非天天基金连接：直接拒绝，不打后端", async () => {
    const flow = makeFlow();
    const noId = await flow.refreshDetail({ ...ERROR_ROW, raw: {} });
    expect(noId.ok).toBe(false);
    expect(noId.message).toContain("交易号");

    const target = ref<typeof TARGET | null>({ ...TARGET, provider: "tzzb" });
    const other = useFlowImport(() => target.value);
    const res = await other.refreshDetail(ERROR_ROW);
    expect(res.ok).toBe(false);
    expect(res.message).toContain("不支持");

    expect(mocks.refreshMcpFlowDetail).not.toHaveBeenCalled();
  });
});
