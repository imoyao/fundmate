/**
 * 指数条偏好（#watchlist 指数个性化设置）的持久化契约测试。
 *
 * 这组用例钉的是**「改得动」之外的那一半**：改动必须真的落盘，且**不依赖任何组件还活着**。
 *
 * ## 为什么要专门测「卸载之后」
 *
 * 旧实现的写盘是 `watch(selected, …)` / `watch(enabled, …)`，而那两个 watcher 是在
 * **组件 setup() 里**创建的 ⇒ 绑在调用方的 effect scope 上，页面一卸载（关页签 / 右键
 * 刷新 / 登出清缓存）就被 stop，而模块级的 `watchStarted` 又挡住了重建。
 * 结果是：顶栏照常显示用户选的指数（内存状态还在），**但再没有任何人写盘**。
 * 用户体感就是「设置存不住，刷新一下又回到默认列表」。
 *
 * `按组件卸载后的 scope 停止` 那条用例就是这条回归的判据：把 `persist` 挪回 watcher、
 * 或把 watcher 建在调用方 scope 里，它必定转红（已用旧实现在本地验证过）。
 *
 * ## 2026-12-15 契约升级：本地格式改信封 + 云端 user_preferences 通道
 *
 * 指数条选择上云（方案 B，docs/design/user-prefs-cloud-sync.md）：本地格式从裸数组
 * 升级为 `{ value, updated_at }` 信封（供「最近修改时间取胜」合并），落盘断言随之
 * 改为信封形态；裸数组旧数据按 ts=0 兼容读取（下方「旧版裸值」用例钉住）。
 * 云端通道（getUserPreference/putUserPreference）在本文件全部 mock：
 * 云端不可达时本地行为必须与上云前完全一致，这是下面整组用例仍然成立的前提。
 */
import { describe, expect, it, vi, beforeEach } from "vitest";
import { effectScope } from "vue";

const KEY_SELECTION = "watchlist-index-bar-selection";
const KEY_MOTION = "watchlist-index-bar-motion";

const m = vi.hoisted(() => {
  const store = new Map<string, unknown>();
  return {
    store,
    getItem: vi.fn(async (key: string) => store.get(key) ?? null),
    setItem: vi.fn(async (key: string, value: unknown) => {
      store.set(key, value);
    }),
    getPref: vi.fn(async () => ({ data: null })),
    putPref: vi.fn(async () => ({ data: {} }))
  };
});

vi.mock("@/utils/localforage", () => ({
  localForage: () => ({ getItem: m.getItem, setItem: m.setItem })
}));
vi.mock("@/api/userPreference", () => ({
  getUserPreference: m.getPref,
  putUserPreference: m.putPref
}));

/** 本地信封（2026-12-15 起统一格式）；updated_at 由写盘时刻生成 */
function envelope(value: unknown): { value: unknown; updated_at: number } {
  return { value, updated_at: expect.any(Number) };
}

/** 让读盘的 then/catch 跑完（node 环境无假定时器需求） */
function flush(): Promise<void> {
  return new Promise(resolve => setTimeout(resolve, 0));
}

async function loadSelectionModule() {
  return await import("@/views/asset/watchlist/composables/useIndexBarSelection");
}

async function loadMotionModule() {
  return await import("@/views/asset/watchlist/composables/useIndexBarMotionPref");
}

beforeEach(() => {
  vi.resetModules();
  vi.clearAllMocks();
  m.store.clear();
});

describe("指数选择：读盘", () => {
  it("盘里有值 → 用盘里的（不覆盖、也不重复写盘）", async () => {
    m.store.set(KEY_SELECTION, ["sz399300", "sz399001"]);
    const { useIndexBarSelection } = await loadSelectionModule();

    const { selected } = useIndexBarSelection();
    await flush();

    expect(selected.value).toEqual(["sz399300", "sz399001"]);
    expect(m.setItem).not.toHaveBeenCalled();
  });

  it("盘里为空 → 回落默认列表，但**不写盘**（写盘会把默认值固化成用户选择）", async () => {
    const { useIndexBarSelection } = await loadSelectionModule();

    const { selected } = useIndexBarSelection();
    await flush();

    expect(selected.value.length).toBeGreaterThan(0);
    expect(m.setItem).not.toHaveBeenCalled();
  });

  it("读盘失败 → 回落默认列表，也不写盘", async () => {
    m.getItem.mockRejectedValueOnce(new Error("IDB blocked"));
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const { useIndexBarSelection } = await loadSelectionModule();

    const { selected } = useIndexBarSelection();
    await flush();

    expect(selected.value.length).toBeGreaterThan(0);
    expect(m.setItem).not.toHaveBeenCalled();
    warn.mockRestore();
  });

  it("脏 key（不在目录中）在读盘时就被剔掉", async () => {
    m.store.set(KEY_SELECTION, ["sh000001", "不存在的东西"]);
    const { useIndexBarSelection } = await loadSelectionModule();

    const { selected } = useIndexBarSelection();
    await flush();

    expect(selected.value).toEqual(["sh000001"]);
  });

  it("旧版裸值（信封升级前的数组）按 ts=0 兼容读取，老数据不丢", async () => {
    m.store.set(KEY_SELECTION, ["sz399300"]);
    const { useIndexBarSelection } = await loadSelectionModule();

    const { selected } = useIndexBarSelection();
    await flush();

    expect(selected.value).toEqual(["sz399300"]);
    // 兼容读取路径不该把裸值固化重写
    expect(m.setItem).not.toHaveBeenCalled();
  });
});

describe("指数选择：写盘与生命周期无关（回归根因）", () => {
  it("组件卸载（effect scope 停止）之后，保存仍然落盘", async () => {
    const { useIndexBarSelection } = await loadSelectionModule();

    // 模拟 IndexMarketBar 首次挂载：调用发生在组件 setup 的 effect scope 里
    const scope = effectScope();
    scope.run(() => useIndexBarSelection());
    await flush();
    // 模拟页面卸载（关页签 / 右键刷新 / 登出清缓存）
    scope.stop();

    const { setSelection } = useIndexBarSelection();
    setSelection(["sh000016", "sz399006"]);
    await flush();

    expect(m.setItem).toHaveBeenCalledWith(
      KEY_SELECTION,
      envelope({ keys: ["sh000016", "sz399006"] })
    );
  });

  it("增删改与排序都落盘（不再依赖 watcher 的 flush 时机）", async () => {
    const { useIndexBarSelection } = await loadSelectionModule();
    m.store.set(KEY_SELECTION, ["sh000001", "sz399001", "sz399006"]);
    const api = useIndexBarSelection();
    await flush();
    m.setItem.mockClear();

    api.addIndex("sz399300");
    expect(m.setItem).toHaveBeenLastCalledWith(
      KEY_SELECTION,
      envelope({ keys: ["sh000001", "sz399001", "sz399006", "sz399300"] })
    );

    api.moveIndex("sz399300", -1);
    expect(m.setItem).toHaveBeenLastCalledWith(
      KEY_SELECTION,
      envelope({ keys: ["sh000001", "sz399001", "sz399300", "sz399006"] })
    );

    api.removeIndex("sh000001");
    expect(m.setItem).toHaveBeenLastCalledWith(
      KEY_SELECTION,
      envelope({ keys: ["sz399001", "sz399300", "sz399006"] })
    );
  });

  it("没有实际变化（重复增 / 越界移动 / 删不存在的）不写盘", async () => {
    m.store.set(KEY_SELECTION, ["sh000001", "sz399001"]);
    const { useIndexBarSelection } = await loadSelectionModule();
    const api = useIndexBarSelection();
    await flush();
    m.setItem.mockClear();

    api.addIndex("sh000001"); // 已在列表
    api.moveIndex("sh000001", -1); // 已是第一个
    api.removeIndex("hkHSI"); // 不在列表

    expect(m.setItem).not.toHaveBeenCalled();
  });

  it("用户先改、读盘后到：迟到的旧值不得覆盖用户选择", async () => {
    m.store.set(KEY_SELECTION, ["sh000001"]);
    const { useIndexBarSelection } = await loadSelectionModule();
    const api = useIndexBarSelection();

    // 读盘尚未 settle 就改了（真实场景：IndexedDB 首次打开较慢）
    api.setSelection(["sz399006"]);
    await flush();

    expect(api.selected.value).toEqual(["sz399006"]);
    expect(m.setItem).toHaveBeenCalledWith(
      KEY_SELECTION,
      envelope({ keys: ["sz399006"] })
    );
  });
});

describe("指数选择：云端同步（2026-12-15 上云）", () => {
  it("云端无值 + 本地有值 → 本地值上云迁移一次（老用户无感抢救）", async () => {
    m.store.set(KEY_SELECTION, ["sh000001"]);
    const { useIndexBarSelection } = await loadSelectionModule();
    useIndexBarSelection();
    await flush();

    expect(m.putPref).toHaveBeenCalledWith("watchlist-index-bar-selection", {
      keys: ["sh000001"]
    });
  });

  it("云端较新 → 云端值胜出并回写本地信封", async () => {
    m.store.set(
      KEY_SELECTION,
      { value: { keys: ["sh000001"] }, updated_at: 1000 }
    );
    m.getPref.mockResolvedValueOnce({
      data: {
        key: KEY_SELECTION,
        value: { keys: ["sz399006"] },
        updated_at: "2026-12-15T00:00:00Z"
      }
    });
    const { useIndexBarSelection } = await loadSelectionModule();

    const { selected } = useIndexBarSelection();
    await flush();

    expect(selected.value).toEqual(["sz399006"]);
    expect(m.setItem).toHaveBeenLastCalledWith(
      KEY_SELECTION,
      envelope({ keys: ["sz399006"] })
    );
    expect(m.putPref).not.toHaveBeenCalled();
  });

  it("云端不可达 / 未登录 → 本地配置照常生效，不上云", async () => {
    m.store.set(KEY_SELECTION, ["sh000001"]);
    m.getPref.mockRejectedValueOnce(new Error("401"));
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const { useIndexBarSelection } = await loadSelectionModule();

    const { selected } = useIndexBarSelection();
    await flush();

    expect(selected.value).toEqual(["sh000001"]);
    expect(m.putPref).not.toHaveBeenCalled();
    warn.mockRestore();
  });
});

describe("滚动开关：写盘与生命周期无关", () => {
  it("切换后落盘；组件卸载后再切也落盘", async () => {
    const { useIndexBarMotionPref } = await loadMotionModule();

    const scope = effectScope();
    scope.run(() => useIndexBarMotionPref());
    await flush();
    scope.stop();

    const { enabled, setEnabled } = useIndexBarMotionPref();
    setEnabled(false);
    await flush();

    expect(enabled.value).toBe(false);
    expect(m.setItem).toHaveBeenCalledWith(KEY_MOTION, false);
  });

  it("盘里是 false → 读到就被关掉（不被默认 true 覆盖）", async () => {
    m.store.set(KEY_MOTION, false);
    const { useIndexBarMotionPref } = await loadMotionModule();

    const { enabled } = useIndexBarMotionPref();
    await flush();

    expect(enabled.value).toBe(false);
    expect(m.setItem).not.toHaveBeenCalled();
  });

  it("读盘失败 → 默认开启，且不写盘", async () => {
    m.getItem.mockRejectedValueOnce(new Error("IDB blocked"));
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const { useIndexBarMotionPref } = await loadMotionModule();

    const { enabled } = useIndexBarMotionPref();
    await flush();

    expect(enabled.value).toBe(true);
    expect(m.setItem).not.toHaveBeenCalled();
    warn.mockRestore();
  });
});
