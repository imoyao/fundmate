/**
 * 错误行补录出口的复制文本口径（P4 §2.3）。
 *
 * 这里的每条断言钉的是「用户复制到剪贴板的东西长什么样」——TSV 行格式必须
 * 稳定，否则贴进 Excel / 备注后列会错位；空 entries 返回 null 让组件提示
 * 「无可复制」，而不是复制出空串让用户误以为复制成功。
 */
import { describe, expect, it } from "vitest";

import {
  buildRawCopyText,
  buildRawEntries,
  friendlyError
} from "../components/flowErrorCopy";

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

describe("friendlyError：技术错误文案人话化", () => {
  it("HTTP 401 翻成可重试的中文引导，不暴露业务键/状态码", () => {
    const text = friendlyError("上游 Skill 网关返回错误（HTTP 401）");
    expect(text).not.toContain("HTTP");
    expect(text).not.toContain("Skill");
    expect(text).toContain("刷新重试");
  });

  it("未知文案原样返回，空值给兜底句", () => {
    expect(friendlyError("上游详情缺少确认日期，未生成导入行")).toBe(
      "上游详情缺少确认日期，未生成导入行"
    );
    expect(friendlyError(null)).toContain("请稍后重试");
  });
});

describe("buildRawEntries：原始数据业务键中文化", () => {
  it("天天基金业务键翻成中文，按映射表顺序优先展示", () => {
    const entries = buildRawEntries({
      statusText: "成功",
      businessType: "卖出回活期宝(有调增)",
      businessCode: "8151",
      tradeId: "c3925a42",
      detail_error: "上游 Skill 网关返回错误（HTTP 401）",
      fundName: "易方达供给改革混合A",
      confirmCount: "292.82元",
      tradeTime: "2026-04-30 13:47:15",
      onWay: false
    });
    const labels = entries.map(item => item.label);
    // detail_error 已在顶部「无法导入的原因」展示，原始字段里不再重复一行
    expect(labels).toEqual([
      "业务类型",
      "业务代码",
      "确认份额/金额",
      "基金名称",
      "交易号",
      "交易时间",
      "交易状态",
      "在途"
    ]);
    expect(labels.join()).not.toMatch(
      /business|onWay|tradeId|detail_error|详情获取失败原因/
    );
    expect(entries.find(item => item.label === "在途")?.value).toBe("否");
  });

  it("空占位符与隐私字段被过滤，未知键兜底键名", () => {
    const entries = buildRawEntries({
      fundCode: "002910",
      confirmCount: "--",
      accountType: "x",
      someNewKey: "v"
    });
    expect(entries).toEqual([
      { label: "基金代码", value: "002910" },
      { label: "someNewKey", value: "v" }
    ]);
  });

  it("非对象 raw 返回空数组", () => {
    expect(buildRawEntries(null)).toEqual([]);
    expect(buildRawEntries("x")).toEqual([]);
  });
});
