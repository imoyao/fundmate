import { beforeEach, describe, expect, it, vi } from "vitest";
import type { AgentModelsCatalog } from "@/api/agentLlm";

/**
 * 只桩目录请求；**不**用 importOriginal 保留真实模块——
 * `@/api/agentLlm` → `@/utils/http` 的真实模块链会拉进 router/supabase，
 * 在没有 Supabase 环境变量的单测环境里直接抛出。
 * `useAgentModels` 只用到这两个函数（类型导入是编译期擦除，不走运行时）。
 */
const { getAgentModels, saveAgentModelSelection } = vi.hoisted(() => ({
  getAgentModels: vi.fn(),
  saveAgentModelSelection: vi.fn()
}));
vi.mock("@/api/agentLlm", () => ({
  getAgentModels,
  saveAgentModelSelection
}));

import { useAgentModels } from "../useAgentModels";

/** 一份完整目录（形状对齐后端 llm_config_views 的 models 端点） */
const FULL_CATALOG: AgentModelsCatalog = {
  selection: {
    kind: "system",
    label: "系统默认",
    model_id: "",
    config_id: null
  },
  system: { kind: "system", label: "系统默认" },
  free: {
    configured: true,
    models: [{ id: "free-1", name: "免费模型" }],
    updated_at: null,
    stale: false,
    available: true
  },
  custom: [],
  free_quota: { used: 0, quota: 10, remaining: 10, period_date: null }
};

describe("useAgentModels.load：目录响应的形状守卫（#3939）", () => {
  beforeEach(() => {
    getAgentModels.mockReset();
  });

  it("完整目录照常写入 catalog", async () => {
    getAgentModels.mockResolvedValue({ data: FULL_CATALOG, message: "ok" });
    const { catalog, load, loadError } = useAgentModels();

    await load();

    expect(catalog.value?.free.models).toHaveLength(1);
    expect(loadError.value).toBe("");
  });

  it("兜底桩那种数组信封（{data: []}）不得被当成目录", async () => {
    // 现状：catalog.value = [] ⇒ 渲染期 `catalog?.free.models` = undefined.models
    // ⇒ TypeError（Vue 只 warn，DOM 冻结）。判据是 catalog 必须归 null。
    getAgentModels.mockResolvedValue({ data: [], message: "" });
    const { catalog, load } = useAgentModels();

    await load();

    expect(catalog.value).toBeNull();
  });

  it("缺 free 的部分对象同样按「没拿到目录」处理", async () => {
    getAgentModels.mockResolvedValue({
      data: { selection: FULL_CATALOG.selection, custom: [] },
      message: ""
    });
    const { catalog, load } = useAgentModels();

    await load();

    expect(catalog.value).toBeNull();
  });

  it("缺 free_quota / custom 的目录也不放行（下游按必填访问它们）", async () => {
    getAgentModels.mockResolvedValue({
      data: {
        selection: FULL_CATALOG.selection,
        free: FULL_CATALOG.free
      },
      message: ""
    });
    const { catalog, load } = useAgentModels();

    await load();

    expect(catalog.value).toBeNull();
  });

  it("形状非法时给出可读的 loadError，而不是静默吞掉", async () => {
    getAgentModels.mockResolvedValue({ data: [], message: "" });
    const { load, loadError } = useAgentModels();

    await load();

    expect(loadError.value).toContain("格式异常");
  });

  it("请求失败仍走既有的 loadError 分支，且不写入 catalog", async () => {
    getAgentModels.mockRejectedValue(new Error("boom"));
    const { catalog, load, loadError } = useAgentModels();

    await load();

    expect(catalog.value).toBeNull();
    expect(loadError.value).toBeTruthy();
  });
});
