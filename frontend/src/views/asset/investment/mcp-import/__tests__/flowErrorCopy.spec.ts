/**
 * 错误行补录出口的复制文本口径（P4 §2.3）。
 *
 * 这里的每条断言钉的是「用户复制到剪贴板的东西长什么样」——TSV 行格式必须
 * 稳定，否则贴进 Excel / 备注后列会错位；空 entries 返回 null 让组件提示
 * 「无可复制」，而不是复制出空串让用户误以为复制成功。
 */
import { describe, expect, it } from "vitest";

import { buildRawCopyText } from "../components/flowErrorCopy";

describe("buildRawCopyText：错误行原始数据复制文本", () => {
  it("空 entries 返回 null（组件据此提示，不复制空串）", () => {
    expect(buildRawCopyText([])).toBeNull();
  });

  it("TSV 行格式：键\\t值，每行一条", () => {
    expect(
      buildRawCopyText([
        { label: "上游操作名", value: "基金转换" },
        { label: "金额", value: "12662.88" }
      ])
    ).toBe("上游操作名\t基金转换\n金额\t12662.88");
  });

  it("值里的换行原样保留（不 Escape 不清洗——用户要看到上游原貌）", () => {
    expect(buildRawCopyText([{ label: "备注", value: "a\nb" }])).toBe(
      "备注\ta\nb"
    );
  });
});
