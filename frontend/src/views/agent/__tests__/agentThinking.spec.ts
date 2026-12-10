/**
 * 「深度思考」开关模块单测（D168 修订 D145）。
 *
 * 盯三件容易出错的事：
 * 1. **映射不能漂**：关 → fast、开 → deep，且**永不产生 auto**（默认行为已改，
 *    若哪天有人「顺手」把关态改回 auto，首字延迟会瞬间退回 20s 级）；
 * 2. **读偏好不能炸**：隐私模式 / 禁用存储 / 存了不认识的值（老版本留下的）
 *    一律回「关」——偏好记不住不该让对话失败；
 * 3. **老键迁移**：三档时代选过「深度」的用户升级后不该被静默降级成快档。
 */
import { describe, it, expect, beforeEach } from "vitest";
import {
  DEEP_OFF_HINT,
  DEEP_ON_HINT,
  deepThinkingHint,
  loadDeepThinking,
  modeForDeep,
  saveDeepThinking
} from "../agentThinking";

class MemoryStorage {
  private store = new Map<string, string>();
  getItem(key: string) {
    return this.store.has(key) ? this.store.get(key)! : null;
  }
  setItem(key: string, value: string) {
    this.store.set(key, String(value));
  }
  removeItem(key: string) {
    this.store.delete(key);
  }
  clear() {
    this.store.clear();
  }
  get length() {
    return this.store.size;
  }
  key(index: number) {
    return [...this.store.keys()][index] ?? null;
  }
}

beforeEach(() => {
  (globalThis as unknown as { localStorage: Storage }).localStorage =
    new MemoryStorage();
});

describe("modeForDeep", () => {
  it("关 → fast，开 → deep（唯一映射口径）", () => {
    expect(modeForDeep(false)).toBe("fast");
    expect(modeForDeep(true)).toBe("deep");
  });

  it("永不产生 auto：两态开关没有「跟随服务端默认」这一档", () => {
    expect([modeForDeep(false), modeForDeep(true)]).not.toContain("auto");
  });
});

describe("deepThinkingHint", () => {
  it("两态各有解释文案（控件上不能出现空 tooltip）", () => {
    expect(deepThinkingHint(false)).toBe(DEEP_OFF_HINT);
    expect(deepThinkingHint(true)).toBe(DEEP_ON_HINT);
    expect(DEEP_OFF_HINT.length).toBeGreaterThan(10);
    expect(DEEP_ON_HINT.length).toBeGreaterThan(10);
  });
});

describe("loadDeepThinking", () => {
  it("没有记录时回「关」（默认不走深度思考）", () => {
    expect(loadDeepThinking()).toBe(false);
  });

  it("记住上次选择（开）", () => {
    saveDeepThinking(true);
    expect(loadDeepThinking()).toBe(true);
  });

  it("记住上次选择（关，且不被老键回灌）", () => {
    globalThis.localStorage.setItem("agent.thinkingMode", "deep");
    saveDeepThinking(false);
    expect(loadDeepThinking()).toBe(false);
  });

  it("老键存过 deep ⇒ 迁移成开（升级不降级）", () => {
    globalThis.localStorage.setItem("agent.thinkingMode", "deep");
    expect(loadDeepThinking()).toBe(true);
  });

  it.each(["auto", "fast", "turbo"])(
    "老键存 %s ⇒ 回关（auto 不再照搬，故默认落到快档）",
    legacy => {
      globalThis.localStorage.setItem("agent.thinkingMode", legacy);
      expect(loadDeepThinking()).toBe(false);
    }
  );

  it("存储坏掉时不抛，静默回「关」", () => {
    (globalThis as unknown as { localStorage: Storage }).localStorage = {
      getItem() {
        throw new Error("denied");
      }
    } as unknown as Storage;
    expect(loadDeepThinking()).toBe(false);
  });
});

describe("saveDeepThinking", () => {
  it("写成 1 / 0（比 JSON 更抗手改）", () => {
    saveDeepThinking(true);
    expect(globalThis.localStorage.getItem("agent.deepThinking")).toBe("1");
    saveDeepThinking(false);
    expect(globalThis.localStorage.getItem("agent.deepThinking")).toBe("0");
  });

  it("写盘失败不抛（偏好不该让对话失败）", () => {
    (globalThis as unknown as { localStorage: Storage }).localStorage = {
      setItem() {
        throw new Error("quota exceeded");
      }
    } as unknown as Storage;
    expect(() => saveDeepThinking(true)).not.toThrow();
  });
});
