/**
 * 交易流水表的行口径（#2712 + 流水页重设计 §三）：日期展示、客户端排序键、类型着色、
 * 持仓三态、代码位、状态声量。
 *
 * 前半段此前散在组件里且**四端各写一份**（日期一处只认 trade_date、一处只认
 * confirm_date），所以单测直接钉住「交易日优先、确认日兜底」与「排序键 = 展示值」。
 *
 * 后半段是重设计引入的四条判据，每一条都对应一种「页面不报错、只是慢慢说谎」的失败：
 * 已清仓判据（#2343 清仓不删行后按 position_id 判会几乎永不命中）、字段缺失被当成
 * 某个值、内部占位码漏到界面、成功标签满屏染色。
 */
import { describe, expect, it } from "vitest";
import {
  assetCodeText,
  CLEARED_BADGE_TITLE,
  compareTradeDate,
  displayTypeOf,
  foldTransferGroups,
  formatTradeDate,
  isAccountLevel,
  isConversionRow,
  isInternalSymbol,
  isSellRow,
  parseMigrationNote,
  positionStateOf,
  statusTone,
  transferEditBlockedReason,
  typeClass,
  typeClassOf,
  typeLabelOf,
  type TransactionRow
} from "../model";

const row = (over: Partial<TransactionRow> = {}) =>
  ({ id: 1, type: "buy", ...over }) as TransactionRow;

describe("formatTradeDate", () => {
  it("交易日优先、确认日兜底", () => {
    expect(
      formatTradeDate(
        row({ trade_date: "2026-06-03", confirm_date: "2026-06-04" })
      )
    ).toBe("2026-06-03");
    expect(
      formatTradeDate(row({ trade_date: null, confirm_date: "2026-06-04" }))
    ).toBe("2026-06-04");
  });

  it("两个日期都没有时给 --", () => {
    expect(formatTradeDate(row())).toBe("--");
  });

  it("接口漏出带时间的值时只印日期（#2712 的 T00:00:00）", () => {
    expect(formatTradeDate(row({ trade_date: "2026-06-03T00:00:00" }))).toBe(
      "2026-06-03"
    );
  });
});

describe("compareTradeDate", () => {
  it("比较有效交易日，而不是只看 trade_date", () => {
    const onlyConfirm = row({ trade_date: null, confirm_date: "2026-06-10" });
    const older = row({ trade_date: "2026-06-01" });
    // 后端口径是 COALESCE(trade_date, confirm_date)：只有确认日的行按确认日参与排序
    expect(compareTradeDate(onlyConfirm, older)).toBeGreaterThan(0);
    expect(compareTradeDate(older, onlyConfirm)).toBeLessThan(0);
  });

  it("同一天返回 0（交给后端 id 兜底，前端不臆造顺序）", () => {
    expect(
      compareTradeDate(
        row({ trade_date: "2026-06-03" }),
        row({ trade_date: null, confirm_date: "2026-06-03" })
      )
    ).toBe(0);
  });
});

describe("typeClass", () => {
  it("买入/存入=涨红，卖出/取出=跌绿，其余中性", () => {
    expect(typeClass("buy")).toBe("txn-type--rise");
    expect(typeClass("deposit")).toBe("txn-type--rise");
    expect(typeClass("sell")).toBe("txn-type--fall");
    expect(typeClass("withdraw")).toBe("txn-type--fall");
    expect(typeClass("dividend")).toBe("txn-type--info");
    expect(typeClass("split")).toBe("txn-type--info");
  });
});

describe("positionStateOf", () => {
  it("读后端下发的三态", () => {
    expect(positionStateOf(row({ position_state: "held" }))).toBe("held");
    expect(positionStateOf(row({ position_state: "cleared" }))).toBe("cleared");
    expect(positionStateOf(row({ position_state: "account" }))).toBe("account");
  });

  it("字段缺失 / 未知值 → unknown，**不**按 position_id 猜", () => {
    // 旧缓存或未升级接口：宁可不出胶囊，也不赌一个可能错的结论。
    // 按 position_id === null 判「已清仓」在 #2343「清仓不删行」之后会让胶囊
    // 几乎永不出现（已清仓的流水 position_id 仍有值）。
    expect(positionStateOf(row({ position_id: null }))).toBe("unknown");
    expect(positionStateOf(row({ position_id: 12 }))).toBe("unknown");
    expect(positionStateOf(row({ position_state: "weird" }))).toBe("unknown");
    expect(positionStateOf(row({ position_state: null }))).toBe("unknown");
  });
});

describe("assetCodeText", () => {
  it("普通持仓给出代码", () => {
    expect(
      assetCodeText(row({ position_state: "held", symbol: "SZ000001" }))
    ).toBe("SZ000001");
  });

  it("内部占位码不显示（写进库是为了对齐字段，不该上屏）", () => {
    expect(
      assetCodeText(row({ position_state: "account", symbol: "__CASH__" }))
    ).toBeNull();
    expect(isInternalSymbol("_CASH_")).toBe(true);
    expect(isInternalSymbol("004369")).toBe(false);
    expect(isInternalSymbol(null)).toBe(false);
  });

  it("资金流水没有代码，不印占位符", () => {
    expect(
      assetCodeText(row({ position_state: "account", symbol: null }))
    ).toBeNull();
    // 即使带了代码（历史数据），账户级流水也不把代码当标的展示
    expect(
      assetCodeText(row({ position_state: "account", symbol: "004369" }))
    ).toBeNull();
  });

  it("空串 / 纯空格视作没有代码", () => {
    expect(
      assetCodeText(row({ position_state: "held", symbol: "   " }))
    ).toBeNull();
    expect(
      assetCodeText(row({ position_state: "held", symbol: null }))
    ).toBeNull();
  });
});

describe("isAccountLevel", () => {
  it("只有 account 态算资金流水；unknown 不算（不知道就别下结论）", () => {
    expect(isAccountLevel(row({ position_state: "account" }))).toBe(true);
    expect(isAccountLevel(row({ position_state: "cleared" }))).toBe(false);
    expect(isAccountLevel(row({ position_state: "held" }))).toBe(false);
    expect(isAccountLevel(row({ position_id: null }))).toBe(false);
  });
});

describe("statusTone", () => {
  it("成功与缺失都静默（常态不染色）", () => {
    expect(statusTone("success")).toBe("silent");
    expect(statusTone(null)).toBe("silent");
    expect(statusTone(undefined)).toBe("silent");
  });

  it("只有异常态出声，且各有各的声量", () => {
    expect(statusTone("failed")).toBe("danger");
    expect(statusTone("pending")).toBe("warning");
    expect(statusTone("cancelled")).toBe("outline");
  });

  it("未知状态也静默：不认识的值不该抢注意力", () => {
    expect(statusTone("weird")).toBe("silent");
  });
});

describe("CLEARED_BADGE_TITLE", () => {
  it("说明为什么保留而不是删除（用户看到胶囊会问这句）", () => {
    expect(CLEARED_BADGE_TITLE).toContain("清仓");
    expect(CLEARED_BADGE_TITLE).toContain("保留");
  });
});

describe("parseMigrationNote", () => {
  it("命中迁移标记：认出批次级别与日期，并把内部标记收进徽标而非正文", () => {
    const r = parseMigrationNote("货基持仓迁移为孤儿流水（L3，2026-08-14）");
    expect(r.isMigration).toBe(true);
    expect(r.batchLevel).toBe("L3");
    expect(r.batchDate).toBe("2026-08-14");
  });

  it("迁移类人话转译：不再把「货基持仓迁移为孤儿流水」甩给用户", () => {
    const r = parseMigrationNote("货基持仓迁移为孤儿流水（L3，2026-08-14）");
    expect(r.displayText).toBe("系统迁移货基持仓时自动生成的记录");
    expect(r.displayText).not.toContain("L3");
    expect(r.displayText).not.toContain("2026-08-14");
  });

  it("全角/半角括号、逗号都容得下", () => {
    expect(
      parseMigrationNote("货基持仓迁移为孤儿流水(L3,2026-08-14)").isMigration
    ).toBe(true);
    expect(
      parseMigrationNote("货基持仓迁移为孤儿流水（L3，2026-08-14）").batchDate
    ).toBe("2026-08-14");
  });

  it("没有批次级别的迁移标记（只有日期）也能识别", () => {
    const r = parseMigrationNote("某迁移备注（2026-08-14）");
    expect(r.isMigration).toBe(true);
    expect(r.batchDate).toBe("2026-08-14");
    expect(r.batchLevel).toBeUndefined();
  });

  it("普通备注原样返回，isMigration=false，绝不吞掉用户自己的内容", () => {
    const normal = "初始买入";
    const r = parseMigrationNote(normal);
    expect(r.isMigration).toBe(false);
    expect(r.displayText).toBe("初始买入");
  });

  it("空 / null / 纯空白不报错，displayText 为空", () => {
    expect(parseMigrationNote("").isMigration).toBe(false);
    expect(parseMigrationNote(null).displayText).toBe("");
    expect(parseMigrationNote(undefined).displayText).toBe("");
    expect(parseMigrationNote("   ").displayText).toBe("");
  });

  it("含日期但不是迁移形态的正文不被误判", () => {
    // 「2026-08-14 买入」没有迁移括号，不该被当成迁移
    const r = parseMigrationNote("2026-08-14 买入");
    expect(r.isMigration).toBe(false);
    expect(r.displayText).toBe("2026-08-14 买入");
  });
});

describe("转换腿的展示口径（设计 §3.4 / §6.6）", () => {
  it("display_type 优先于 txn_type：转换腿不再显示成买入/卖出", () => {
    const out = row({
      type: "sell",
      display_type: "convert",
      conversion: { role: "out" }
    });
    const inn = row({
      type: "buy",
      display_type: "convert",
      conversion: { role: "in" }
    });
    const refund = row({
      type: "deposit",
      display_type: "convert",
      conversion: { role: "refund" }
    });
    expect(displayTypeOf(out)).toBe("convert");
    expect(isConversionRow(out)).toBe(true);
    expect(typeLabelOf(out)).toBe("转换转出");
    expect(typeLabelOf(inn)).toBe("转换转入");
    expect(typeLabelOf(refund)).toBe("转换退款");
    // 转换是内部划转，不套买入红/卖出绿
    expect(typeClassOf(out)).toBe("txn-type--info");
    expect(typeClassOf(inn)).toBe("txn-type--info");
  });

  it("普通流水仍走 TXN_TYPE_LABELS，着色不变", () => {
    expect(typeLabelOf(row({ type: "buy" }))).toBe("买入");
    expect(typeLabelOf(row({ type: "sell" }))).toBe("卖出");
    expect(typeClassOf(row({ type: "buy" }))).toBe("txn-type--rise");
    expect(typeClassOf(row({ type: "sell" }))).toBe("txn-type--fall");
  });

  it("旧接口没有 display_type 时退回 type，不影响存量行", () => {
    expect(displayTypeOf(row({ type: "buy" }))).toBe("buy");
    expect(isConversionRow(row({ type: "buy" }))).toBe(false);
  });
});

describe("转托管腿与折叠（转托管设计 §4）", () => {
  const leg = (
    id: number,
    role: "out" | "in",
    symbol: string,
    overrides: Partial<TransactionRow> = {}
  ): TransactionRow => ({
    id,
    type: role === "out" ? "sell" : "buy",
    display_type: "transfer",
    transfer: {
      role,
      group_no: "Z20261204AAAA",
      direction: "OTC->EXCHANGE",
      peer_symbol: role === "out" ? "SZ161715" : "161715"
    },
    symbol,
    quantity: 390,
    price: 2.561,
    amount: 998.79,
    fee: role === "out" ? 5 : 0,
    ...overrides
  });

  it("同组两腿折成一行：本体取转出腿，组信息挂 transfer_group", () => {
    const rows = [
      leg(1, "out", "161715"),
      leg(2, "in", "SZ161715"),
      { id: 3, type: "buy", symbol: "SZ000001" } as TransactionRow
    ];
    const folded = foldTransferGroups(rows);
    expect(folded).toHaveLength(2);
    expect(folded[0].id).toBe(1);
    expect(folded[0].transfer_group).toMatchObject({
      group_no: "Z20261204AAAA",
      quantity: 390,
      from_symbol: "161715",
      to_symbol: "SZ161715"
    });
    expect(folded[1].transfer_group).toBeUndefined();
  });

  it("折叠行类型标签是「转托管」、着色中性；腿按角色显示", () => {
    const [folded] = foldTransferGroups([
      leg(1, "out", "161715"),
      leg(2, "in", "SZ161715")
    ]);
    expect(typeLabelOf(folded)).toBe("转托管");
    expect(typeClassOf(folded)).toBe("txn-type--info");
    expect(typeLabelOf(leg(9, "out", "161715"))).toBe("转托管转出");
    expect(typeLabelOf(leg(10, "in", "SZ161715"))).toBe("转托管转入");
  });

  it("分页边界单腿过页：不折叠，保持腿形态（不会读成真实买卖）", () => {
    const rows = [
      leg(1, "out", "161715"),
      { id: 3, type: "buy" } as TransactionRow
    ];
    const folded = foldTransferGroups(rows);
    expect(folded).toHaveLength(2);
    expect(folded[0].transfer_group).toBeUndefined();
    expect(typeLabelOf(folded[0])).toBe("转托管转出");
  });

  it("原行顺序保留：折行出现在转出腿原本的位置", () => {
    const rows = [
      { id: 0, type: "dividend" } as TransactionRow,
      leg(1, "out", "161715"),
      { id: 5, type: "deposit" } as TransactionRow,
      leg(2, "in", "SZ161715")
    ];
    const folded = foldTransferGroups(rows);
    expect(folded.map(r => r.id)).toEqual([0, 1, 5]);
  });

  it("成组行编辑置灰：腿与折叠行都给原因，普通行给空串", () => {
    expect(transferEditBlockedReason(leg(1, "out", "161715"))).not.toBe("");
    const [folded] = foldTransferGroups([
      leg(1, "out", "161715"),
      leg(2, "in", "SZ161715")
    ]);
    expect(transferEditBlockedReason(folded)).not.toBe("");
    expect(
      transferEditBlockedReason({ id: 3, type: "buy" } as TransactionRow)
    ).toBe("");
  });
});

/**
 * 「所属轮次」入口的判据（流水页遗留项）。
 *
 * 这条判据决定「哪个按钮存在」。判错的两种方向都很难看：
 * 判窄了 ⇒ 转换转出这类真实卖出 leg 没有入口，用户以为那笔不算一轮；
 * 判宽了 ⇒ 买入 / 资金流水 / 内部占位码上多出一个按钮，点了只说「未找到」。
 */
describe("isSellRow", () => {
  it("卖出且有代码 → 有入口", () => {
    expect(isSellRow(row({ type: "sell", symbol: "600519" }))).toBe(true);
  });

  it("转换转出（type=sell、display_type=convert）→ 仍有入口", () => {
    // 后端 `_aggregate` 只认 txn_type=='sell'，转换转出在清仓周期里就是一条卖出 leg
    expect(
      isSellRow(
        row({ type: "sell", display_type: "convert", symbol: "161715" })
      )
    ).toBe(true);
  });

  it("买入 / 分红 / 资金流水 → 无入口（还没卖过的持仓没有轮次）", () => {
    expect(isSellRow(row({ type: "buy", symbol: "600519" }))).toBe(false);
    expect(isSellRow(row({ type: "dividend", symbol: "600519" }))).toBe(false);
    expect(isSellRow(row({ type: "withdraw", symbol: null }))).toBe(false);
  });

  it("无代码或内部占位码 → 无入口（无从反查身份键）", () => {
    expect(isSellRow(row({ type: "sell", symbol: "" }))).toBe(false);
    expect(isSellRow(row({ type: "sell", symbol: null }))).toBe(false);
    expect(isSellRow(row({ type: "sell", symbol: "_CASH_" }))).toBe(false);
  });
});
