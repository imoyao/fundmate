import { describe, expect, it } from "vitest";

import { completenessOf } from "../fundPoolFacts";

const BASIS =
  "证据完备度 = 四项定期报告事实的已披露数 / 4，只描述数据覆盖，不是投资评分或建议";

describe("P6-3 探索/热度榜证据完备度", () => {
  it("已披露完整时给出覆盖计数与口径说明", () => {
    const out = completenessOf({
      fund_code: "610001",
      evidence_completeness: {
        covered: 4,
        total: 4,
        coverage: "available",
        missing: [],
        basis: BASIS,
        reason: null
      }
    });
    expect(out.text).toBe("4 / 4");
    expect(out.title).toBe(BASIS);
    expect(out.title).toContain("不是投资评分");
  });

  it("部分披露时列出缺失项，不把缺失当 0", () => {
    const out = completenessOf({
      fund_code: "610002",
      evidence_completeness: {
        covered: 2,
        total: 4,
        coverage: "partial",
        missing: ["经理自持区间", "盈利投资者占比"],
        basis: BASIS,
        reason: null
      }
    });
    expect(out.text).toBe("2 / 4");
    expect(out.title).toContain("经理自持区间 / 盈利投资者占比");
  });

  it("无证据字段时降级为 —", () => {
    expect(completenessOf({ fund_code: "610003" })).toEqual({
      text: "—",
      title: "本地无定期报告扩展指标"
    });
  });
});
