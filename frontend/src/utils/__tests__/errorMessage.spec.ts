import { describe, expect, it } from "vitest";

import {
  errorMessageOf,
  isTimeoutError,
  TIMEOUT_ERROR_TEXT
} from "@/utils/errorMessage";

/**
 * #3611：传输层把 axios 超时英文原文换成中文友好文案后的判据网。
 *
 * 关键场景：拦截器就地替换 `error.message` 后，超时文案变中文。所有依赖
 * 「message 含 timeout」判断的地方必须改用 isTimeoutError，否则静默失效。
 */
describe("isTimeoutError", () => {
  it("认得 axios 超时码 ECONNABORTED（替换前后都成立）", () => {
    expect(isTimeoutError({ code: "ECONNABORTED", message: "boom" })).toBe(
      true
    );
    expect(
      isTimeoutError({ code: "ECONNABORTED", message: TIMEOUT_ERROR_TEXT })
    ).toBe(true);
  });

  it("认得拦截前的英文原文 timeout of Nms exceeded", () => {
    expect(isTimeoutError({ message: "timeout of 10000ms exceeded" })).toBe(
      true
    );
    expect(isTimeoutError({ message: "timeout of 120000 ms exceeded" })).toBe(
      true
    );
  });

  it("认得拦截后已被替换的中文文案", () => {
    expect(isTimeoutError({ message: TIMEOUT_ERROR_TEXT })).toBe(true);
  });

  it("后端信封里的中文超时也算（message 优先取 response.data.message）", () => {
    expect(
      isTimeoutError({ response: { data: { message: TIMEOUT_ERROR_TEXT } } })
    ).toBe(true);
  });

  it("非超时不误判", () => {
    expect(
      isTimeoutError({ message: "Request failed with status code 400" })
    ).toBe(false);
    expect(
      isTimeoutError({ code: "ERR_NETWORK", message: "Network Error" })
    ).toBe(false);
    expect(isTimeoutError(null)).toBe(false);
    expect(isTimeoutError(undefined)).toBe(false);
    expect(isTimeoutError("timeout")).toBe(false);
  });
});

describe("errorMessageOf 安全取值", () => {
  it("字符串 / null 不二次抛错", () => {
    expect(errorMessageOf("直接抛的字符串")).toBe("直接抛的字符串");
    expect(errorMessageOf(null)).toBe("");
    expect(errorMessageOf({})).toBe("");
  });

  it("后端信封 message 优先于 Error.message", () => {
    expect(
      errorMessageOf({
        message: "英文原文",
        response: { data: { message: "中文后端" } }
      })
    ).toBe("中文后端");
  });
});
