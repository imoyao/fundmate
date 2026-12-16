/**
 * 自选列偏好合并策略单测（#1337 方案 B）：
 *
 * 1. pickNewer——「最近修改时间取胜」纯函数，覆盖单侧有值 / 双侧 / 相等四分支；
 * 2. stripStamp——上云 payload 剥离本地时钟字段；
 * 3. 接线守卫（源码断言）：composable 必须真的双写（本地 + 云端）且用同一 key。
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { pickNewer, stripStamp, type PrefStamp } from "../watchlistColumnPrefs";

const stamp = (name: string, ts: number): PrefStamp => ({
  settings: { hidden: [name] },
  ts
});

describe("pickNewer（最近修改时间取胜）", () => {
  it("只有一侧有值 → 用那一侧", () => {
    const only = stamp("a", 100);
    expect(pickNewer(only, null)).toBe(only);
    expect(pickNewer(null, only)).toBe(only);
  });

  it("双侧都有 → ts 更新者胜", () => {
    const older = stamp("old", 100);
    const newer = stamp("new", 200);
    expect(pickNewer(older, newer)).toBe(newer);
    expect(pickNewer(newer, older)).toBe(newer);
  });

  it("相等时本地胜（避免无谓的云端覆盖写）", () => {
    const local = stamp("local", 100);
    const cloud = stamp("cloud", 100);
    expect(pickNewer(local, cloud)).toBe(local);
  });

  it("两侧都无 → null", () => {
    expect(pickNewer(null, null)).toBeNull();
  });
});

describe("stripStamp", () => {
  it("剥离 updated_at，其余字段原样保留", () => {
    const settings = {
      hidden: ["a"],
      shown: ["b"],
      order: ["x", "y"],
      updated_at: 1729
    };
    expect(stripStamp(settings)).toEqual({
      hidden: ["a"],
      shown: ["b"],
      order: ["x", "y"]
    });
  });
});

describe("composable 接线守卫（源码断言）", () => {
  const source = readFileSync(
    fileURLToPath(
      new URL("../useWatchlistColumnVisibility.ts", import.meta.url)
    ),
    "utf-8"
  );

  // 2026-12-15：本地 ↔ 云端同步流水线收口进 useSyncedPreference 共享骨架
  // （旧守卫断言的 `getUserPreference<ColumnSettings>(STORAGE_KEY)` /
  //  `putUserPreference(STORAGE_KEY,` / `pickNewer(local, cloudStamp)` 已随之搬走）。
  // 守卫意图不变：双写必须走云端通道、合并必须用纯函数——但现在这条链路
  // 全仓只有骨架一处实现，故守卫改为「接线必须委托骨架 + 本文件禁止手写」。
  it("双写接线：走共享同步骨架，云端键来自登记表", () => {
    expect(source).toContain("useSyncedPreference<ColumnSettings>");
    expect(source).toContain("PREFERENCE_KEYS.WATCHLIST_COLUMN_SETTINGS");
  });

  it("合并时序委托骨架：本文件不再手写 pickNewer / 云端调用", () => {
    expect(source).not.toContain("pickNewer(");
    expect(source).not.toContain("getUserPreference(");
    expect(source).not.toContain("putUserPreference(");
  });
});
