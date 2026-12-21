import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

/**
 * 份额卡片不铺流水行守卫（2026-12-21 一致性改造 §2.2 第 5 条）。
 *
 * `adjustment_txns` 后端 `.all()` 无 limit，一个持仓几十笔补录就铺几十行，
 * 展开卡片成流水墙。修法：卡片只留「含 N 笔」计数 + 数字诊断 + 按钮，
 * 完整流水进就地抽屉。这里防回潮——有人再把 v-for 流水行加回卡片即转红。
 */
const source = readFileSync(
  new URL("../ShareIntegrityPanel.vue", import.meta.url),
  "utf8"
);

describe("份额卡片展开态零流水行", () => {
  it("不在卡片内 v-for 渲染 adjustment_txns", () => {
    expect(source).not.toContain('v-for="txn in item.adjustment_txns"');
    expect(source).not.toContain("share-integrity__txns");
  });

  it("保留「含 N 笔」计数与去核对入口（信息分层不丢）", () => {
    expect(source).toContain("含 {{ item.adjustment_txns.length }} 笔对账补录");
    expect(source).toContain("@click=\"emit('go-transactions', item)\"");
  });

  it("抽屉承接完整流水（去核对接就地抽屉）", () => {
    const indexSource = readFileSync(
      new URL("../../index.vue", import.meta.url),
      "utf8"
    );
    expect(indexSource).toContain('@go-transactions="openTrailDrawer"');
  });
});
