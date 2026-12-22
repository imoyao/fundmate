import { beforeEach, describe, expect, it, vi } from "vitest";
import { nextTick, ref } from "vue";

/** ElMessage 只在超限瞬间打一次，这里只关心「是否提示 / 提示几次」 */
const { warning } = vi.hoisted(() => ({ warning: vi.fn() }));
vi.mock("element-plus", () => ({ ElMessage: { warning } }));

import {
  clampByCodePoints,
  COMPOSER_MAX_CHARS,
  useComposerLimit
} from "../composerLimit";

describe("clampByCodePoints：按码点截断（与后端 len() 同口径）", () => {
  it("不把代理对劈成两半（emoji 按 1 个码点算）", () => {
    // JS 的 String.length 此时是 6（每个 😀 占 2 个 UTF-16 unit），
    // 若用 slice 就会劈出半个字符；按码点截断才是「前端过后端也过」。
    expect(clampByCodePoints("😀😀😀", 2)).toBe("😀😀");
  });

  it("未超过上限时原样返回", () => {
    expect(clampByCodePoints("测试内容", 10)).toBe("测试内容");
  });

  it("恰好等于上限时不截断", () => {
    expect(clampByCodePoints("测试", 2)).toBe("测试");
  });
});

describe("useComposerLimit：超限截断 + 只提示一次", () => {
  beforeEach(() => {
    warning.mockClear();
  });

  it("上限内不动值、不提示", async () => {
    const v = ref("正常提问");
    useComposerLimit(v, 10);
    v.value = "再补一句";
    await nextTick();
    expect(v.value).toBe("再补一句");
    expect(warning).not.toHaveBeenCalled();
  });

  it("超限就地截断到上限，并提示一次", async () => {
    const v = ref("");
    useComposerLimit(v, 5);
    v.value = "一二三四五六七八";
    await nextTick();
    expect(v.value).toBe("一二三四五");
    expect(warning).toHaveBeenCalledTimes(1);
  });

  it("持续超限不重复轰炸（同一轮只提示一次）", async () => {
    const v = ref("");
    useComposerLimit(v, 5);
    v.value = "一二三四五六七";
    await nextTick();
    v.value = `${v.value}八九十`;
    await nextTick();
    expect(warning).toHaveBeenCalledTimes(1);
  });

  it("回落到上限以下后再超限，会再提示（用户再粘一次该收到提醒）", async () => {
    const v = ref("");
    useComposerLimit(v, 5);
    v.value = "一二三四五六七";
    await nextTick();
    v.value = "短";
    await nextTick();
    v.value = "一二三四五六七";
    await nextTick();
    expect(warning).toHaveBeenCalledTimes(2);
  });

  it("emoji 超限按码点算（不会因 UTF-16 口径提前截断）", async () => {
    const v = ref("");
    useComposerLimit(v, 2);
    v.value = "😀😀😀";
    await nextTick();
    expect(v.value).toBe("😀😀");
  });

  it("上限常量与后端 AgentChatRequest.message 的 max_length 同值", () => {
    // 改这里必须同步 backend/app/domains/agent/schemas.py 的 _MESSAGE_MAX_LEN，
    // 否则前端放行、后端 422。
    expect(COMPOSER_MAX_CHARS).toBe(2000);
  });
});
