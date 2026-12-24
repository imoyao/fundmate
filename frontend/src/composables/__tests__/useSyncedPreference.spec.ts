/**
 * useSyncedPreference · 云端偏好同步骨架的时序契约测试（2026-12-15 方案 B）。
 *
 * 这个骨架是四处偏好（列显隐 / 快捷筛选 / 探市 banner / 指数条）的唯一同步流水线，
 * 这里钉的是**时序契约**本身（模块 docstring 的四条），接入方各自的值校验
 * 由各接入方的 spec 负责（如 indexBarPrefs.spec.ts）。
 *
 * 环境说明：vitest 是 node 环境，localStorage 用 vi.stubGlobal 挂假实现；
 * localForage / userPreference API 全部 mock。
 */
import { describe, expect, it, vi, beforeEach } from "vitest";

const m = vi.hoisted(() => {
  const idb = new Map<string, unknown>();
  const ls = new Map<string, string>();
  return {
    idb,
    ls,
    idbGet: vi.fn(async (key: string) => idb.get(key) ?? null),
    idbSet: vi.fn(async (key: string, value: unknown) => {
      idb.set(key, value);
    }),
    getPref: vi.fn(async () => ({ data: null })),
    putPref: vi.fn(async () => ({ data: {} }))
  };
});

vi.mock("@/utils/localforage", () => ({
  localForage: () => ({ getItem: m.idbGet, setItem: m.idbSet })
}));
vi.mock("@/api/userPreference", () => ({
  getUserPreference: m.getPref,
  putUserPreference: m.putPref
}));

/** node 环境无 window：挂最小 localStorage 假实现（同步 Map） */
function stubLocalStorage(): void {
  vi.stubGlobal("window", {
    localStorage: {
      getItem: (k: string) => m.ls.get(k) ?? null,
      setItem: (k: string, v: string) => {
        m.ls.set(k, v);
      },
      removeItem: (k: string) => {
        m.ls.delete(k);
      }
    }
  });
}

function flush(): Promise<void> {
  return new Promise(resolve => setTimeout(resolve, 0));
}

/** 被测偏好：值就是字符串（校验规则 = 非空字符串），够窄、语义直白 */
async function freshPref(options?: { store?: "localForage" | "localStorage" }) {
  const mod = await import("@/composables/useSyncedPreference");
  const pref = mod.useSyncedPreference<string>({
    cloudKey: "test-pref",
    localKey: "test-pref-local",
    normalize: raw => (typeof raw === "string" && raw.length > 0 ? raw : null),
    defaultValue: "",
    ...options
  });
  return pref;
}

const envelope = (value: unknown) => ({
  value,
  updated_at: expect.any(Number)
});

beforeEach(() => {
  vi.resetModules();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
  m.idb.clear();
  m.ls.clear();
  m.getPref.mockImplementation(async () => ({ data: null }));
});

describe("load：本地先行", () => {
  it("localForage 路径：本地有信封 → 先应用本地，云端一直不回也不阻塞", async () => {
    m.idb.set("test-pref-local", { value: "local-v", updated_at: 500 });
    m.getPref.mockImplementation(() => new Promise(() => undefined)); // 永挂起
    const pref = await freshPref();
    void pref.load();
    await flush();

    expect(pref.value.value).toBe("local-v");
    expect(m.idbSet).not.toHaveBeenCalled();
    expect(m.putPref).not.toHaveBeenCalled();
  });

  it("localStorage 路径：创建时同步首读（提示条首帧即生效，不闪默认值）", async () => {
    stubLocalStorage();
    m.ls.set(
      "test-pref-local",
      JSON.stringify({ value: "ls-v", updated_at: 1 })
    );
    const pref = await freshPref({ store: "localStorage" });

    expect(pref.value.value).toBe("ls-v"); // load() 之前就该生效
  });

  it("旧版裸值（无信封的字符串）按 ts=0 兼容读取", async () => {
    m.idb.set("test-pref-local", "legacy-v");
    const pref = await freshPref();
    void pref.load();
    await flush();

    expect(pref.value.value).toBe("legacy-v");
    // ts=0：云端若返回任何带时间戳的值都应胜出 → 不在此处回传上云
    // （本用例云端无值 → 走迁移，见下组）
  });

  // 旧版扁平格式（值对象自带 updated_at，如列显隐 / 快捷筛选历史数据）沿用其
  // 时钟做合并的迁移契约，由接入方集成测试钉住：
  // watchlistQuickFilters.spec「本地较新 → 本地生效并单向回传云端」
  // 用的就是扁平旧格式夹具——若骨架把它当 ts=0，该用例的 putPref 断言必红。
});

describe("load：云端合并（pickNewer 最近修改时间取胜）", () => {
  it("云端较新 → 应用云端值并回写本地（带云端时间戳）", async () => {
    m.idb.set("test-pref-local", { value: "old", updated_at: 1000 });
    m.getPref.mockResolvedValueOnce({
      data: {
        key: "test-pref",
        value: "cloud-v",
        updated_at: "2026-12-15T00:00:00Z"
      }
    });
    const pref = await freshPref();
    void pref.load();
    await flush();

    expect(pref.value.value).toBe("cloud-v");
    expect(m.idbSet).toHaveBeenLastCalledWith(
      "test-pref-local",
      envelope("cloud-v")
    );
    expect(m.putPref).not.toHaveBeenCalled();
  });

  it("本地较新 → 单向回传云端一次（不做同步环）", async () => {
    m.idb.set("test-pref-local", {
      value: "fresh",
      updated_at: Date.now() + 60_000
    });
    m.getPref.mockResolvedValueOnce({
      data: {
        key: "test-pref",
        value: "stale",
        updated_at: "2026-01-01T00:00:00Z"
      }
    });
    const pref = await freshPref();
    void pref.load();
    await flush();

    expect(pref.value.value).toBe("fresh");
    expect(m.putPref).toHaveBeenCalledTimes(1);
    expect(m.putPref).toHaveBeenCalledWith("test-pref", "fresh");
  });

  it("云端无值 + 本地有 → 本地值上云迁移（老用户首访无感抢救）", async () => {
    m.idb.set("test-pref-local", { value: "migrate", updated_at: 1 });
    const pref = await freshPref();
    void pref.load();
    await flush();

    expect(pref.value.value).toBe("migrate");
    expect(m.putPref).toHaveBeenCalledWith("test-pref", "migrate");
  });

  it("云端无值 + 本地无 → 什么都不写", async () => {
    const pref = await freshPref();
    void pref.load();
    await flush();

    expect(pref.value.value).toBe("");
    expect(m.idbSet).not.toHaveBeenCalled();
    expect(m.putPref).not.toHaveBeenCalled();
  });

  it("云端值损坏（normalize 为 null）→ 维持本地，不迁移不覆盖", async () => {
    m.idb.set("test-pref-local", { value: "keep", updated_at: 1 });
    m.getPref.mockResolvedValueOnce({
      data: { key: "test-pref", value: 42, updated_at: "2026-12-15T00:00:00Z" }
    });
    const pref = await freshPref();
    void pref.load();
    await flush();

    expect(pref.value.value).toBe("keep");
    expect(m.putPref).not.toHaveBeenCalled();
    expect(m.idbSet).not.toHaveBeenCalled();
  });

  it("云端不可达 / 未登录（401）→ 本地照常生效，不上云", async () => {
    m.idb.set("test-pref-local", { value: "offline", updated_at: 1 });
    m.getPref.mockRejectedValueOnce(new Error("401"));
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const pref = await freshPref();
    void pref.load();
    await flush();

    expect(pref.value.value).toBe("offline");
    expect(m.putPref).not.toHaveBeenCalled();
    warn.mockRestore();
  });

  it("竞态：云端未回时用户已 save → 迟到的云端值被丢弃", async () => {
    let resolveCloud: (v: unknown) => void = () => undefined;
    m.getPref.mockImplementation(
      () =>
        new Promise(resolve => {
          resolveCloud = resolve;
        })
    );
    const pref = await freshPref();
    const loading = pref.load();
    await flush();

    pref.save("user-v"); // 用户在云端响应前显式动作
    resolveCloud({
      data: {
        key: "test-pref",
        value: "late-cloud",
        updated_at: "2026-12-15T00:00:00Z"
      }
    });
    await loading;
    await flush();

    expect(pref.value.value).toBe("user-v");
    // save 已双写本地与云端；迟到的 GET 不再触发第二次 PUT
    expect(m.putPref).toHaveBeenCalledTimes(1);
    expect(m.putPref).toHaveBeenCalledWith("test-pref", "user-v");
  });
});

describe("save：用户显式动作三写", () => {
  it("内存生效 + 本地信封 + 云端 PUT", async () => {
    const pref = await freshPref();
    void pref.load();
    await flush();

    pref.save("next-v");
    expect(pref.value.value).toBe("next-v");
    expect(m.idbSet).toHaveBeenLastCalledWith(
      "test-pref-local",
      envelope("next-v")
    );
    expect(m.putPref).toHaveBeenCalledWith("test-pref", "next-v");
  });

  it("云端 PUT 失败 → 静默（本地已生效，不抛出）", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const pref = await freshPref();
    void pref.load();
    await flush();

    m.putPref.mockRejectedValueOnce(new Error("network down"));
    expect(() => pref.save("still-works")).not.toThrow();
    await flush();
    expect(pref.value.value).toBe("still-works");
    warn.mockRestore();
  });

  it("load 幂等：重复调用只同步一次", async () => {
    const pref = await freshPref();
    void pref.load();
    void pref.load();
    await flush();

    expect(m.getPref).toHaveBeenCalledTimes(1);
  });
});
