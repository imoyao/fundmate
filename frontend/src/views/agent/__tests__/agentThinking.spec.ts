/**
 * 思考档位模块单测（D145）。
 *
 * 盯两件容易出错的事：
 * 1. **读档位不能炸**：隐私模式 / 禁用存储 / 存了不认识的值（老版本留下的）
 *    一律回「自动」——档位只是偏好，记不住不该让对话失败；
 * 2. **三档齐全且顺序固定**：控件按 THINKING_MODES 渲染，缺一档用户就没法选。
 */
import { describe, it, expect, beforeEach } from "vitest";
import {
  THINKING_HINTS,
  THINKING_LABELS,
  THINKING_MODES,
  loadThinkingMode,
  saveThinkingMode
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

describe("三档定义", () => {
  it("三档齐全、顺序固定（自动在前）", () => {
    expect([...THINKING_MODES]).toEqual(["auto", "fast", "deep"]);
  });

  it("每档都有短名与解释（控件上不能出现空白项）", () => {
    for (const mode of THINKING_MODES) {
      expect(THINKING_LABELS[mode]).toBeTruthy();
      expect(THINKING_HINTS[mode]).toBeTruthy();
    }
  });
});

describe("loadThinkingMode", () => {
  it("没有记录时回「自动」", () => {
    expect(loadThinkingMode()).toBe("auto");
  });

  it("记住上次选择", () => {
    saveThinkingMode("fast");
    expect(loadThinkingMode()).toBe("fast");
  });

  it("存了不认识的值（老版本留下的）回「自动」", () => {
    globalThis.localStorage.setItem("agent.thinkingMode", "turbo");
    expect(loadThinkingMode()).toBe("auto");
  });

  it("存储坏掉时不抛，静默回「自动」", () => {
    (globalThis as unknown as { localStorage: Storage }).localStorage = {
      getItem() {
        throw new Error("denied");
      }
    } as unknown as Storage;
    expect(loadThinkingMode()).toBe("auto");
  });
});

describe("saveThinkingMode", () => {
  it("写盘失败不抛（偏好不该让对话失败）", () => {
    (globalThis as unknown as { localStorage: Storage }).localStorage = {
      setItem() {
        throw new Error("quota exceeded");
      }
    } as unknown as Storage;
    expect(() => saveThinkingMode("deep")).not.toThrow();
  });
});
