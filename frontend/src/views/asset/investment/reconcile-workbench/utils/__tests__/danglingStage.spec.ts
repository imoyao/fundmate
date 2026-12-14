/**
 * 阶段归属（漏斗）判据层的单测（2026-11-13）。
 *
 * spec：docs/working-notes/recon-funnel-2026-11-13.md §3.1。
 *
 * 这张网钉住三件会让漏斗重新长出第二入口的事：
 *  ① `danglingStageOf` 脱离 `danglingNextStep` 另写一份条件 → 阶段归属与
 *     动作名各算一次，卡片写着 A、点进去做 B（2026-11-13 刚修过的漂移）；
 *  ② 分桶漏阶段（比如把 rebuild 并回别处）→ 该阶段的流水在队列里消失；
 *  ③ 空组混进某个阶段 → 队列出现「没有可处理交易」的假待办。
 */
import { describe, expect, it } from "vitest";
import {
  DANGLING_ACTION_LABEL,
  DANGLING_STAGES,
  bucketByStage,
  danglingNextStep,
  danglingStageOf,
  groupStage
} from "../danglingRefEnrichScope";

describe("danglingStageOf：全部输入组合的阶段归属", () => {
  /**
   * 2（symbol 空/非空）× 2（fixable）× 2（txnCount 0/非 0）= 8 种组合全部
   * 断言，与 `danglingNextStep` 的语义一一对应。变异探针③（另写一份条件、
   * 不走 danglingNextStep）必须在这张真值表上转红——漏掉任何一格
   * （最典型是 empty → null）都会被抓。
   */
  function stageOf(
    symbol: string | null,
    fixable: boolean,
    txnCount: number
  ): string | null {
    return danglingStageOf({ symbol, fixable, txnCount });
  }

  it("与 danglingNextStep 的四种状态一一对应（empty → null）", () => {
    // 空组优先于一切：不是阶段，是「不展示」
    expect(stageOf("SZ128021", true, 0)).toBeNull();
    expect(stageOf(null, true, 0)).toBeNull();
    // 能挂回优先于缺代码：后端已判定归属，补字段没有意义
    expect(stageOf("SZ128021", true, 7)).toBe("reattach");
    expect(stageOf(null, true, 3)).toBe("reattach");
    // 缺代码 → 补全信息（补字段真的能解决）
    expect(stageOf(null, false, 7)).toBe("fill");
    expect(stageOf("", false, 7)).toBe("fill");
    expect(stageOf("   ", false, 7)).toBe("fill");
    // 代码齐、没有同标的持仓行 → 重建持仓
    expect(stageOf("SZ128021", false, 7)).toBe("rebuild");
  });

  it("确实由 danglingNextStep 派生：逐格等价于它去掉 empty", () => {
    for (const symbol of [null, "", "SZ128021"]) {
      for (const fixable of [true, false]) {
        for (const txnCount of [0, 7]) {
          const input = { symbol, fixable, txnCount };
          const step = danglingNextStep(input);
          expect(danglingStageOf(input)).toBe(step === "empty" ? null : step);
        }
      }
    }
  });
});

describe("DANGLING_STAGES：固定顺序 fill → unowned → reattach → mislink → rebuild", () => {
  it("顺序稳定且恰好五个阶段", () => {
    expect(DANGLING_STAGES).toEqual([
      "fill",
      "unowned",
      "reattach",
      "mislink",
      "rebuild"
    ]);
  });

  it("每个阶段都有动作名（动作名与阶段键同源，不允许缺项）", () => {
    for (const stage of DANGLING_STAGES) {
      expect(DANGLING_ACTION_LABEL[stage]).toBeTruthy();
    }
    expect(DANGLING_ACTION_LABEL.fill).toBe("补全信息");
    // unowned 是唯一「同一阶段里不同组做不同事」的阶段（补字段 / 重建 / 等夜间回填 /
    // 只能删除），动作名只能是导航名，不能预设动作——单组动作见 unownedOutcome。
    expect(DANGLING_ACTION_LABEL.unowned).toBe("逐组处理");
    expect(DANGLING_ACTION_LABEL.reattach).toBe("确认挂回");
    expect(DANGLING_ACTION_LABEL.mislink).toBe("改挂到正确标的");
    expect(DANGLING_ACTION_LABEL.rebuild).toBe("重建持仓");
  });
});

describe("groupStage：组级判据走同一条派生链", () => {
  it("吃后端组的最小形状（symbol / fixable / txn_count）", () => {
    expect(groupStage({ symbol: "001982", fixable: true, txn_count: 7 })).toBe(
      "reattach"
    );
    expect(groupStage({ symbol: "001982", fixable: false, txn_count: 7 })).toBe(
      "rebuild"
    );
    expect(groupStage({ symbol: "", fixable: false, txn_count: 7 })).toBe(
      "fill"
    );
  });

  it("空组返回 null：空阶段不产出（防御，后端不该给出空组）", () => {
    expect(
      groupStage({ symbol: "001982", fixable: true, txn_count: 0 })
    ).toBeNull();
  });

  /**
   * 错挂组（`mislinked`）不参与 `danglingNextStep` 派生：
   * 它的 `fixable` 含义是「有同标的持仓可改挂」，照派生规则（fixable → reattach）
   * 会被判成「回补关联」，点进去却做「改挂」—— 卡片写着 A、点进去做 B。
   */
  it("错挂组归 mislink，不因 fixable=true 被误判成 reattach", () => {
    expect(
      groupStage({
        symbol: "SZ127041",
        fixable: true,
        txn_count: 1,
        mislinked: true
      })
    ).toBe("mislink");
    expect(
      groupStage({
        symbol: "SZ127041",
        fixable: false,
        txn_count: 1,
        mislinked: true
      })
    ).toBe("mislink");
  });

  /**
   * 无归属组（#3126）**必须短路**，这条是它的核心回归：
   * 组上没有任何持仓指针（fixable 恒 false、candidates 为空），阶段只表示类别；
   * 具体动作由 `unownedOutcome` 按组判定（补字段 / 重建 / 等夜间回填 / 建清仓持仓 / 只能删除）。
   * 若不短路，派生规则「代码齐 + fixable=false → rebuild」会把净额 ≤ 0 的组也派生成
   * rebuild——用户照界面提示点下去，后端必按「净额 ≤ 0 不能重建」拒绝。
   */
  it("无归属组归 unowned，补上 symbol 后仍落 unowned（不被派生成 rebuild）", () => {
    // 缺码形态：照 fill 的派生规则会落 fill，但 unowned 标记优先
    expect(
      groupStage({
        symbol: "",
        fixable: false,
        txn_count: 7,
        unowned: true
      })
    ).toBe("unowned");
    // 核心回归：补上代码后，照派生规则会落 rebuild，必须仍停在 unowned
    expect(
      groupStage({
        symbol: "SZ128081",
        fixable: false,
        txn_count: 7,
        unowned: true
      })
    ).toBe("unowned");
    // 防御：即便后端误给 fixable=true，也不能派生成 reattach
    expect(
      groupStage({
        symbol: "SZ128081",
        fixable: true,
        txn_count: 7,
        unowned: true
      })
    ).toBe("unowned");
  });
});

describe("bucketByStage：分桶与顺序", () => {
  const fillA = { key: "a", symbol: "", fixable: false, txn_count: 2 };
  const fillB = { key: "b", symbol: "", fixable: false, txn_count: 3 };
  const reattachA = { key: "c", symbol: "001982", fixable: true, txn_count: 7 };
  const reattachB = { key: "d", symbol: "600519", fixable: true, txn_count: 1 };
  const rebuildA = { key: "e", symbol: "001983", fixable: false, txn_count: 4 };
  const mislinkA = {
    key: "mislink|12|SZ127041",
    symbol: "SZ127041",
    fixable: true,
    txn_count: 1,
    mislinked: true
  };
  const unownedA = {
    key: "unowned|20|",
    symbol: "",
    fixable: false,
    txn_count: 250,
    unowned: true
  };

  it("五桶互斥完备：每一组恰好落进一个桶", () => {
    const buckets = bucketByStage([
      fillA,
      reattachA,
      rebuildA,
      fillB,
      reattachB,
      mislinkA,
      unownedA
    ]);
    expect(buckets.fill).toEqual([fillA, fillB]);
    expect(buckets.unowned).toEqual([unownedA]);
    expect(buckets.reattach).toEqual([reattachA, reattachB]);
    expect(buckets.mislink).toEqual([mislinkA]);
    expect(buckets.rebuild).toEqual([rebuildA]);
  });

  it("桶内保持输入顺序，不排序", () => {
    const buckets = bucketByStage([reattachB, reattachA]);
    expect(buckets.reattach).toEqual([reattachB, reattachA]);
  });

  it("空组不落进任何桶", () => {
    const buckets = bucketByStage([
      fillA,
      { key: "empty", symbol: "001982", fixable: true, txn_count: 0 }
    ]);
    const total = DANGLING_STAGES.reduce(
      (sum, stage) => sum + buckets[stage].length,
      0
    );
    expect(total).toBe(1);
  });

  it("空输入 → 五桶全空（调用方据此跳过空阶段，不产出队列项）", () => {
    const buckets = bucketByStage([]);
    expect(buckets).toEqual({
      fill: [],
      unowned: [],
      reattach: [],
      mislink: [],
      rebuild: []
    });
  });
});
