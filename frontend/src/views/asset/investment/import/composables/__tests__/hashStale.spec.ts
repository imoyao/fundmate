/**
 * 「人工改过数字 ⇒ 服务端指纹作废」（`hash_stale`）的不变量。
 *
 * 背景：预览行带着服务端算好的 `import_hash` 回到前端，而指纹的输入是
 * `source|确认日|symbol|业务类型|份额|净值`。前端一旦改了 symbol（补码 / 清码 /
 * 债券别名手填 / 批量填码）或份额、净值（原地改数量单价），这个 hash 就与行内容
 * 脱钩：它不再代表这条流水的真实标的，且「同一份对账单再导一次」会算出不同的键
 * ⇒ 去重失效、重复入库，而全程没有任何报错。
 *
 * 为什么前端只置标、不重算：算法在服务端（`compute_record_hash`），前端复制一份
 * 必然漂移；`confirm` 端见到 `hash_stale` 会按新值重算（#3432）。
 *
 * 判据分两层：
 * - **行为层**：`markHashStale` / `recalcAfterEdit`（可单测的部分）；
 * - **源码契约层**：Vue 组件里的写入点跑不了单测，按「函数体内必须出现置标」断言。
 *   这条的价值不在于覆盖那几行，而是挡住**下一个**新增的写入点——它一旦漏标，
 *   行为层测试全绿，只有这条会红。
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { markHashStale } from "../previewRow";
import type { PreviewRow } from "../previewRow";
import { recalcAfterEdit } from "../cellEditLogic";

const read = (rel: string): string =>
  readFileSync(new URL(rel, import.meta.url), "utf8");

/** 剥掉注释：断言前必须做——注释里正在解释「为什么要有置标」，会被全文匹配当成证据 */
function codeOnly(src: string): string {
  return src.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/[^\n]*/g, "");
}

/** 取某个函数（含 async）的函数体：从 `function 名字(` 到下一个函数声明之前 */
function bodyOf(src: string, fnName: string): string {
  const start = src.search(new RegExp(`function\\s+${fnName}\\s*\\(`));
  expect(start, `未找到函数 ${fnName}`).toBeGreaterThanOrEqual(0);
  const rest = src.slice(start + 1);
  const next = rest.search(/\n\s*(?:async\s+)?function\s+/);
  return next === -1 ? rest : rest.slice(0, next);
}

function row(over: Partial<PreviewRow> = {}): PreviewRow {
  return {
    _rowKey: "row_0",
    symbol: "110011",
    name: "易方达中小盘",
    quantity: 100,
    price: 2,
    amount: 200,
    ...over
  } as PreviewRow;
}

describe("markHashStale（置标本身）", () => {
  it("标记所有传入的行，且不改动行内容", () => {
    const a = row({ _rowKey: "a" });
    const b = row({ _rowKey: "b" });

    markHashStale(a, b);

    expect(a.hash_stale).toBe(true);
    expect(b.hash_stale).toBe(true);
    expect(a.symbol).toBe("110011");
    expect(a.quantity).toBe(100);
  });

  it("幂等：重复标记不抛错、不改其他字段", () => {
    const a = row();
    markHashStale(a);
    markHashStale(a);
    expect(a.hash_stale).toBe(true);
    expect(Object.keys(a).sort()).toEqual(
      [
        "_rowKey",
        "amount",
        "hash_stale",
        "name",
        "price",
        "quantity",
        "symbol"
      ].sort()
    );
  });
});

describe("recalcAfterEdit 同时置标（份额/净值也是指纹输入）", () => {
  it("改数量：金额重算 + 指纹作废", () => {
    const r = row({ quantity: 100, price: 2, amount: 200 });
    recalcAfterEdit(r, "quantity");
    expect(r.amount).toBe(200);
    expect(r.hash_stale).toBe(true);
  });

  it("改单价：金额重算 + 指纹作废", () => {
    const r = row({ quantity: 10, price: 2, amount: 20 });
    recalcAfterEdit(r, "price");
    expect(r.amount).toBe(20.0);
    expect(r.hash_stale).toBe(true);
  });

  it("改金额：反算单价 + 指纹作废", () => {
    const r = row({ quantity: 10, price: 2, amount: 25 });
    recalcAfterEdit(r, "amount");
    expect(r.price).toBe(2.5);
    expect(r.hash_stale).toBe(true);
  });

  it("改手续费也置标：不在指纹里，但重算是幂等的，宁多标不漏标", () => {
    const r = row();
    recalcAfterEdit(r, "fee");
    expect(r.hash_stale).toBe(true);
    expect(r.amount).toBe(200);
  });
});

describe("源码契约：改 symbol 的写入点必须置标", () => {
  /**
   * 补码 / 清码只有一个实现（`codeBinding.setRowsCode`）：写 `symbol` 与
   * `markHashStale` 必须在同一个函数里。此前抽屉与批量入口各写一份，抽屉那份
   * 漏了份额修边，两处已经开始漂移。
   */
  it("唯一写码实现 setRowsCode 同时置标", () => {
    const body = bodyOf(codeOnly(read("../codeBinding.ts")), "setRowsCode");
    expect(body).toMatch(/\.symbol\s*=(?!=)/);
    expect(body).toContain("markHashStale(");
  });

  /**
   * 旧写入点必须**委托**给共享实现，不许自己再写一遍 `row.symbol = ...`：
   * 直接写会绕过「只给真正变了的行置标」与净值回填口径。
   */
  const DELEGATED: Array<[string, string, string]> = [
    ["补码（名称 → 代码 + 补净值）", "../useFundMatchDrawer.ts", "bindRows"],
    ["清码（撤销匹配）", "../useFundMatchDrawer.ts", "clearMatch"],
    ["批量填充证券代码", "../useImportWizard.ts", "batchFillCode"]
  ];

  it.each(DELEGATED)("%s：%s 的 %s 委托共享实现", (_label, file, fnName) => {
    const body = bodyOf(codeOnly(read(file)), fnName);
    expect(body).toContain("setRowsCode(");
    expect(body).not.toMatch(/\.symbol\s*=(?!=)/);
  });

  /**
   * 手填代码（#3625 新增出口）不许自己开一个写入点：写码 + 置标 + 快照都在
   * `bindRows` 里。这条挡住的是「以后再加一个入口时顺手写一句 row.symbol =」——
   * 那种写法行为层全绿，只有这里会红。
   */
  it("手填与搜索绑定共用 bindRows，不新开写入点", () => {
    const src = codeOnly(read("../useFundMatchDrawer.ts"));
    for (const fnName of ["applyMatch", "confirmManual"]) {
      const body = bodyOf(src, fnName);
      expect(body, `${fnName} 应委托 bindRows`).toContain("bindRows(");
      expect(body).not.toMatch(/\.symbol\s*=(?!=)/);
      expect(body).not.toContain("setRowsCode(");
    }
  });

  /**
   * 行内改码（打新中签别名 → 上市代码）只有单行、没有产品名分组，仍由单元格
   * 自己写；但置标不能少（旧指纹是按别名算的）。
   */
  it("债券别名手填代码：ProductCell 的 saveSymbolEdit 内有置标", () => {
    const body = bodyOf(
      codeOnly(read("../../components/ProductCell.vue")),
      "saveSymbolEdit"
    );
    expect(body).toMatch(/\.symbol\s*=(?!=)/);
    expect(body).toContain("markHashStale(");
  });
});
