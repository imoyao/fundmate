/**
 * 对账中心首屏快照（#3963）的缓存层判据。
 *
 * 这一层只做「取 / 存 / 丢弃」，所以用例全部对着**行为**断言：往返、版本不符、
 * 无家庭归属、超大、存储抛错。任何一条写错都会让首屏拿别人的数据、或拿一份
 * 结构已经变了的旧数据当真相——两种都比「转圈」严重。
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

const store = vi.hoisted(() => ({
  items: new Map<string, unknown>(),
  setItem: vi.fn(),
  getItem: vi.fn(),
  removeItem: vi.fn(),
  keys: vi.fn(),
  failGet: false,
  failSet: false
}));

const auth = vi.hoisted(() => ({
  getMe: vi.fn()
}));

vi.mock("@/api/auth", () => auth);
vi.mock("@/utils/localforage", () => ({
  localForage: () => ({
    setItem: store.setItem,
    getItem: store.getItem,
    removeItem: store.removeItem,
    keys: store.keys
  })
}));

import {
  formatSnapshotTime,
  resetSnapshotIdentity,
  useWorkbenchSnapshot,
  type WorkbenchSnapshotData
} from "../useWorkbenchSnapshot";

function emptyData(): WorkbenchSnapshotData {
  return {
    discs: [],
    eItems: [],
    ghostGroups: [],
    ghostIgnored: [],
    taxItems: [],
    taxTotals: {
      totalCents: 0,
      pendingCount: 0,
      deferredCount: 0,
      exemptCount: 0
    },
    danglingRefs: null,
    orphanLedgers: null,
    shareItems: [],
    dividendEvidenceItems: [],
    pendingDraftCount: 0
  };
}

describe("#3963 对账中心首屏快照缓存", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    store.items.clear();
    store.failGet = false;
    store.failSet = false;
    // 家庭归属在模块内缓存，用例之间必须重置，否则第一条用例的 familyId 会漏给后续
    resetSnapshotIdentity();
    auth.getMe.mockResolvedValue({ data: { family: { id: 42 } } });

    store.setItem.mockImplementation((k: string, v: unknown) => {
      if (store.failSet) throw new Error("quota");
      store.items.set(k, v);
      return Promise.resolve(v);
    });
    store.getItem.mockImplementation((k: string) => {
      if (store.failGet) throw new Error("idb broken");
      return Promise.resolve(store.items.get(k) ?? null);
    });
    store.removeItem.mockImplementation((k: string) => {
      store.items.delete(k);
      return Promise.resolve();
    });
    store.keys.mockImplementation(() =>
      Promise.resolve([...store.items.keys()])
    );
  });

  it("存了能取回，且按 familyId 分键", async () => {
    const snap = useWorkbenchSnapshot();
    await expect(snap.save(emptyData())).resolves.toBe(true);

    expect([...store.items.keys()]).toEqual(["recon-snapshot:v1:42"]);

    const loaded = await snap.load();
    expect(loaded?.version).toBe(1);
    expect(loaded?.data).toMatchObject({ pendingDraftCount: 0, discs: [] });
  });

  it("家庭归属拿不到时既不读也不写", async () => {
    auth.getMe.mockResolvedValue({ data: {} });
    const snap = useWorkbenchSnapshot();

    await expect(snap.save(emptyData())).resolves.toBe(false);
    await expect(snap.load()).resolves.toBeNull();
    expect(store.setItem).not.toHaveBeenCalled();
    expect(store.getItem).not.toHaveBeenCalled();
  });

  it("版本不符的旧快照直接丢弃并清理，不做字段重映射", async () => {
    store.items.set("recon-snapshot:v1:42", { version: 0, data: {} });
    const snap = useWorkbenchSnapshot();

    await expect(snap.load()).resolves.toBeNull();
    expect(store.removeItem).toHaveBeenCalledWith("recon-snapshot:v1:42");
  });

  it("超过体积上限不写（宁可贵一次首屏，也不把存储塞满）", async () => {
    const snap = useWorkbenchSnapshot();
    const huge = emptyData();
    huge.discs = Array.from({ length: 4000 }, () => ({
      id: 1,
      domain: "B",
      symbol: "S",
      discrepancy_type: "quantity",
      note: "x".repeat(400)
    })) as unknown as WorkbenchSnapshotData["discs"];

    await expect(snap.save(huge)).resolves.toBe(false);
    expect(store.setItem).not.toHaveBeenCalled();
  });

  it("存储抛错时读写都不外抛：缓存挂了页面必须照常工作", async () => {
    store.failGet = true;
    store.failSet = true;
    const snap = useWorkbenchSnapshot();

    await expect(snap.load()).resolves.toBeNull();
    await expect(snap.save(emptyData())).resolves.toBe(false);
  });

  it("登出按前缀清干净：会话已失效、解析不出家庭归属时也必须真的删掉", async () => {
    const snap = useWorkbenchSnapshot();
    await snap.save(emptyData());
    // 模拟登出后：getMe 401 ⇒ 家庭归属拿不到
    resetSnapshotIdentity();
    auth.getMe.mockRejectedValue(new Error("401"));
    store.items.set("recon-snapshot:v1:7", { version: 1, data: {} });

    await snap.clearAll();

    // 两个家庭的快照都要没：按 familyId 清会在这条路上静默空转
    expect([...store.items.keys()]).toEqual([]);
  });

  it("清前缀时不动别人的键", async () => {
    store.items.set("recon-draft:C", { rows: [] });
    store.items.set("recon-snapshot:v1:42", { version: 1, data: {} });

    await useWorkbenchSnapshot().clearAll();

    expect([...store.items.keys()]).toEqual(["recon-draft:C"]);
  });
});

describe("快照时间的展示（只在「这是旧数据」时用）", () => {
  it("给出本地时区的 MM-DD HH:mm", () => {
    const at = new Date(2026, 11, 22, 9, 5).getTime();
    expect(formatSnapshotTime(at)).toBe("12-22 09:05");
  });

  it("缺失 / 非法一律空串，不用占位冒充「有时间」", () => {
    expect(formatSnapshotTime(null)).toBe("");
    expect(formatSnapshotTime(undefined)).toBe("");
    expect(formatSnapshotTime(Number.NaN)).toBe("");
  });
});
