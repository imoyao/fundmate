/**
 * 「7 个后端域 → 一条用户待办队列」映射层的回归网（2026-11-07）。
 *
 * 钉住三件事：
 * 1. **翻译完整**：队列项的可见文本里不许出现英文枚举、ISO 带 T、复合主键、
 *    裸负号、`#12` 这类内部标识（三张截图里的问题）。
 * 2. **不新增业务判据**：`state` 只反映后端 `fixable` / `block_reason`。
 * 3. **和式不变量**（design.md:858）：分诊卡条数 = 队列项 count 之和，
 *    状态分段器计数 = 队列项按状态分组之和，不各数一遍。
 */
import { describe, expect, it } from "vitest";

import type {
  DanglingRefGroup,
  DanglingRefList,
  DiscrepancyItem,
  DividendEvidenceItem,
  DividendTaxPendingItem,
  GhostDuplicateGroupItem,
  OrphanLedgerGroup,
  OrphanLedgerList,
  ShareIntegrityItem
} from "@/api/reconciliation";
import type { ReconciliationItem } from "@/api/eaccount";
import {
  DEFAULT_QUEUE_FILTER,
  batchableItems,
  buildReconQueue,
  countBySegment,
  countJudgeItemsByTask,
  danglingStageItem,
  filterQueue,
  queueBatchOptions,
  segmentOf,
  sortQueue,
  type ReconQueueSource
} from "../reconQueue";

function emptySource(): ReconQueueSource {
  return {
    discrepancies: [],
    eItems: [],
    ghostGroups: [],
    ghostIgnored: [],
    taxItems: [],
    dangling: null,
    orphan: null
  };
}

function danglingGroup(over: Partial<DanglingRefGroup> = {}): DanglingRefGroup {
  return {
    key: "20|001982",
    ledger_id: 20,
    symbol: "001982",
    txn_count: 7,
    dangling_position_ids: [25],
    net_units: 71.68,
    live_position: {
      id: 697,
      symbol: "001982",
      quantity: 96.41,
      ownership_status: "active"
    },
    candidates: [],
    batch_id: 1,
    batch_label: "2026-06-07 18:33",
    flags: ["has_candidate", "net_mismatch"],
    fixable: true,
    block_reason: null,
    transactions: [
      {
        id: 57,
        txn_type: "buy",
        trade_date: "2025-12-12T00:00:00",
        confirm_date: null,
        symbol: "001982",
        quantity: 1.05,
        amount: 1.05,
        position_id: 25
      }
    ],
    ...over
  };
}

function orphanGroup(over: Partial<OrphanLedgerGroup> = {}): OrphanLedgerGroup {
  return {
    key: "ledger:12",
    resolved_ledger: { id: 12, name: "同花顺（银河证券）" },
    txn_count: 26,
    block_reason: null,
    batch_id: 2,
    batch_label: "2026-11-02 14:24",
    transactions: [
      {
        id: 3029,
        txn_type: "dividend_tax",
        trade_date: null,
        confirm_date: null,
        symbol: null,
        asset_type: null,
        account_name: "同花顺（银河证券）",
        amount: -17.5,
        created_at: null,
        resolved_ledger_id: 12,
        block_reason: null
      }
    ],
    ...over
  };
}

const TAX_ROW: DividendTaxPendingItem = {
  symbol: "600519",
  name: "贵州茅台",
  account_name: "中金公司",
  year: 2026,
  status: "待核对",
  dividend_cents: 4600,
  dividend_on: "2026-08-21",
  tax_cents: 0,
  tax_on: null,
  ratio_pct: null
};

describe("翻译完整性：队列的可见文本里没有后端存储码", () => {
  it("域 F 的复合主键 / flags / active / ISO 时间都不出现（阶段聚合项）", () => {
    const source = emptySource();
    source.dangling = {
      total: 7,
      group_count: 1,
      batch_count: 1,
      null_symbol: 0,
      null_trade_date: 0,
      fixable_count: 7,
      groups: [danglingGroup()],
      batches: []
    } satisfies DanglingRefList;

    // 漏斗（2026-11-13）：域 F 在队列里是每阶段一条聚合项，标题是阶段名，
    // 标的退到事实行；flags / 存储码 / ISO 一律不出现。
    const item = buildReconQueue(source).find(i => i.sourceDomain === "F")!;
    const visible = [item.title, item.summary, ...item.facts].join(" ");

    expect(item.id).toBe("dangling-reattach");
    expect(item.title).toBe("可挂回的流水");
    expect(visible).not.toContain("20|001982");
    expect(visible).not.toContain("has_candidate");
    expect(visible).not.toContain("net_mismatch");
    expect(visible).not.toContain("active");
    expect(visible).not.toContain("T00:00:00");
    expect(visible).not.toContain("#697");
    expect(visible).toContain("已找到现存持仓");
    expect(visible).toContain("001982");
  });

  it("域 G 的 dividend_tax / -17.5 元 / → #12 / 实现说明都不出现", () => {
    const source = emptySource();
    source.orphan = {
      total: 26,
      fixable_count: 26,
      blocked_count: 0,
      batch_count: 1,
      groups: [orphanGroup()],
      batches: []
    } satisfies OrphanLedgerList;

    const item = buildReconQueue(source).find(i => i.sourceDomain === "G")!;
    const visible = [item.title, item.summary, ...item.facts].join(" ");

    expect(visible).toContain("同花顺（银河证券）");
    expect(visible).not.toContain("dividend_tax");
    expect(visible).not.toContain("→ #12");
    expect(visible).not.toContain("按账户名精确同名唯一判定");
    expect(visible).not.toContain("-17.5 元");
    expect(item.state).toBe("ready");
  });
});

describe("状态只翻译后端判据，前端不自行推导", () => {
  it("fixable=true → 可直接处理；fixable=false → 需先补全信息", () => {
    const source = emptySource();
    source.dangling = {
      total: 9,
      group_count: 2,
      batch_count: 1,
      null_symbol: 0,
      null_trade_date: 0,
      fixable_count: 7,
      groups: [
        danglingGroup(),
        danglingGroup({
          key: "20|001983",
          symbol: "001983",
          fixable: false,
          txn_count: 2,
          block_reason: "缺标的代码，补全后才能继续",
          live_position: null
        })
      ],
      batches: []
    } satisfies DanglingRefList;

    const items = buildReconQueue(source).filter(i => i.sourceDomain === "F");
    expect(items.map(i => i.state)).toEqual(["ready", "incomplete"]);
    // 批量件数 = 可直接处理聚合项的组数（2026-11-13 恢复纳入 danglingStage）
    expect(batchableItems(items)).toHaveLength(1);
  });

  /**
   * 错挂阶段（2026-11-13）：这类流水挂着**现存**持仓、只是标的对不上，
   * 既不是悬空也不是「待重建」—— 它要单独一个阶段，否则那批数据在界面上
   * 完全不可见（既不在悬空列表里，又进不了任何既有修法）。
   */
  it("错挂组自成一个阶段：状态是「需要我判断」，不进批量，也不冒充回补/重建", () => {
    const source = emptySource();
    source.dangling = {
      total: 8,
      group_count: 2,
      batch_count: 0,
      null_symbol: 0,
      null_trade_date: 0,
      fixable_count: 1,
      groups: [
        danglingGroup({ batch_id: null }),
        danglingGroup({
          key: "mislink|12|SZ127041",
          symbol: "SZ127041",
          ledger_id: 12,
          fixable: true,
          txn_count: 1,
          batch_id: null,
          batch_label: "",
          flags: ["mislinked", "no_target"],
          mislinked: true,
          fix_mode: "rebuild",
          wrong_positions: [
            {
              id: 488,
              symbol: "SZ128033",
              quantity: 30,
              ownership_status: "active"
            }
          ]
        })
      ],
      batches: []
    } satisfies DanglingRefList;

    const items = buildReconQueue(source).filter(i => i.sourceDomain === "F");
    const mislink = items.find(i => i.id === "dangling-mislink")!;

    expect(mislink.task).toBe("repair");
    expect(mislink.state).toBe("judge");
    expect(mislink.actionLabel).toBe("改挂到正确标的");
    expect(mislink.count).toBe(1);
    expect(mislink.summary).toContain("别的标的");
    expect(mislink.facts).toContain("涉及标的 SZ127041");
    // 错挂组没有导入批次语义，不许编一条假批次（"来自多个批次的导入" 同样是假话）
    expect(mislink.facts.some(f => f.includes("批次"))).toBe(false);
    expect(mislink.batchId).toBeNull();
    // 「需要我判断」不进批量：没有任何一键批量改挂的写路径
    expect(batchableItems(items)).toHaveLength(1);
    expect(batchableItems(items)[0]!.id).toBe("dangling-reattach");
  });

  it("组级可回填但逐条有一条 blocked → 整组仍需先补全（不吞掉 blocked 行）", () => {
    const source = emptySource();
    source.orphan = {
      total: 2,
      fixable_count: 1,
      blocked_count: 1,
      batch_count: 1,
      groups: [
        orphanGroup({
          transactions: [
            ...orphanGroup().transactions,
            {
              id: 3030,
              txn_type: "bond_redeem",
              trade_date: null,
              confirm_date: null,
              symbol: null,
              asset_type: null,
              account_name: "未知账户",
              amount: 100,
              created_at: null,
              resolved_ledger_id: null,
              block_reason: "找不到唯一同名账本"
            }
          ]
        })
      ],
      batches: []
    } satisfies OrphanLedgerList;

    const item = buildReconQueue(source).find(i => i.sourceDomain === "G")!;
    expect(item.state).toBe("incomplete");
  });

  it("已忽略的重复交易归「已处理」，不计入待办数", () => {
    const source = emptySource();
    source.ghostIgnored = [
      {
        id: 1,
        fingerprint: "fp-1",
        symbol: "600519",
        confirm_date: "2026-10-20",
        txn_type: "buy",
        amount_yuan: 17000,
        ledger_names: ["主账本"],
        reason: null,
        ignored_at: null
      }
    ];
    const item = buildReconQueue(source).find(
      i => i.payload.kind === "ghostIgnored"
    )!;
    expect(item.state).toBe("done");
    expect(segmentOf(item)).toBe("done");
  });
});

describe("分段计数与队列同源", () => {
  function fullSource(): ReconQueueSource {
    const source = emptySource();
    source.discrepancies = [
      {
        id: 1,
        domain: "B",
        ledger_id: 1,
        symbol: "000001",
        discrepancy_type: "quantity",
        expected_value: 100,
        actual_value: 90,
        diff: -10,
        status: "pending",
        is_permanent: false,
        first_detected_at: null,
        updated_at: null
      }
    ];
    source.taxItems = [TAX_ROW];
    source.dangling = {
      total: 7,
      group_count: 1,
      batch_count: 1,
      null_symbol: 0,
      null_trade_date: 0,
      fixable_count: 7,
      groups: [danglingGroup()],
      batches: []
    } satisfies DanglingRefList;
    source.orphan = {
      total: 26,
      fixable_count: 26,
      blocked_count: 0,
      batch_count: 1,
      groups: [orphanGroup()],
      batches: []
    } satisfies OrphanLedgerList;
    return source;
  }

  it("分段计数 = 队列按 segmentOf 分组的件数", () => {
    const items = buildReconQueue(fullSource());
    const counts = countBySegment(items, "all");
    expect(counts).toEqual({ ready: 2, judge: 2, done: 0 });
    expect(Object.values(counts).reduce((a, b) => a + b, 0)).toBe(items.length);
  });

  it("judge 段内类型计数按任务归集", () => {
    const items = buildReconQueue(fullSource());
    expect(countJudgeItemsByTask(items, "verify")).toBe(1); // 差异 B
    expect(countJudgeItemsByTask(items, "supplement")).toBe(1); // 分红税
    expect(countJudgeItemsByTask(items, "repair")).toBe(0);
  });

  it("筛选四个维度同时生效，互不覆盖", () => {
    const items = buildReconQueue(fullSource());
    expect(
      filterQueue(items, {
        task: "repair",
        segment: "ready",
        keyword: "001982",
        batchId: 1
      })
    ).toHaveLength(1);
    expect(
      filterQueue(items, {
        task: "repair",
        segment: "ready",
        keyword: "不存在的标的",
        batchId: 1
      })
    ).toHaveLength(0);
  });

  it("默认排序把「待确认」排在最前", () => {
    const items = sortQueue(buildReconQueue(fullSource()));
    expect(segmentOf(items[0])).toBe("ready");
  });

  it("批次选项只列真实批次且去重", () => {
    const options = queueBatchOptions(buildReconQueue(fullSource()));
    expect(options.map(o => o.id)).toEqual([1, 2]);
    expect(options[0].label).toContain("来自 2026-06-07 的导入");
  });
});

/* ── 第三轮：D/F/G 统一口径「标题=名称、代码作次要事实行」 ─────────────── */
describe("D/F/G 条目标题取 display_name，代码降级为事实行", () => {
  function ghostGroup(
    over: Partial<GhostDuplicateGroupItem> = {}
  ): GhostDuplicateGroupItem {
    return {
      fingerprint: "fp-ghost",
      symbol: "SH515250",
      symbol_identity: "515250",
      confirm_date: "2026-10-20",
      txn_type: "buy",
      amount_yuan: 17000,
      ledger_ids: [1, 2],
      ledger_names: ["主账本", "备用账本"],
      count: 2,
      transactions: [],
      ...over
    };
  }

  it("域 D：正文只说疑似重复，下一步只在底部 stateReason 出现一次", () => {
    const row = buildReconQueue({
      ...emptySource(),
      ghostGroups: [ghostGroup()]
    }).find(i => i.payload.kind === "ghost");
    expect(row?.summary).toContain("疑似在 2 个账本里各记了一次");
    expect(row?.summary).not.toContain("对着流水核一下");
    expect(row?.stateReason).toBe("对着流水核一下，看留哪一份");
  });

  it("域 D：代码跟在名称后作为标题后缀，事实行不再出现「代码 X」tag", () => {
    const items = buildReconQueue({
      ...emptySource(),
      ghostGroups: [ghostGroup({ display_name: "中证 500ETF 联接" })]
    });
    const row = items.find(i => i.payload.kind === "ghost")!;
    expect(row.title).toBe("中证 500ETF 联接 · SH515250");
    expect(row.facts.join(" ")).not.toContain("代码");
  });

  it("域 D：display_name 为 null 时标题回落代码，事实行不重复代码", () => {
    const items = buildReconQueue({
      ...emptySource(),
      ghostGroups: [ghostGroup({ display_name: null })]
    });
    const row = items.find(i => i.payload.kind === "ghost")!;
    expect(row.title).toBe("SH515250");
    expect(row.facts.join(" ")).not.toContain("代码");
  });

  it("域 D 已忽略条目同样走名称口径，不再裸插值 symbol", () => {
    const items = buildReconQueue({
      ...emptySource(),
      ghostIgnored: [
        {
          id: 1,
          fingerprint: "fp-1",
          symbol: "SH515250",
          display_name: "中证 500ETF 联接",
          confirm_date: "2026-10-20",
          txn_type: "buy",
          amount_yuan: 17000,
          ledger_names: ["主账本"],
          reason: null,
          ignored_at: null
        }
      ]
    });
    const row = items.find(i => i.payload.kind === "ghostIgnored")!;
    expect(row.title).toBe("中证 500ETF 联接 · SH515250");
    expect(row.facts.join(" ")).not.toContain("代码");
  });

  it("域 D 已忽略条目 symbol 快照为 null 时标题给可执行提示而非空白", () => {
    const items = buildReconQueue({
      ...emptySource(),
      ghostIgnored: [
        {
          id: 1,
          fingerprint: "fp-1",
          symbol: null,
          display_name: null,
          confirm_date: null,
          txn_type: null,
          amount_yuan: null,
          ledger_names: [],
          reason: null,
          ignored_at: null
        }
      ]
    });
    const row = items.find(i => i.payload.kind === "ghostIgnored")!;
    expect(row.title).toBe("标的代码未填");
  });

  it("域 F：display_name 存在时名称进事实行，标题让位阶段名（漏斗聚合）", () => {
    const source = emptySource();
    source.dangling = {
      total: 7,
      group_count: 1,
      batch_count: 1,
      null_symbol: 0,
      null_trade_date: 0,
      fixable_count: 7,
      groups: [danglingGroup({ display_name: "华安创业板 50" })],
      batches: []
    } satisfies DanglingRefList;
    const row = buildReconQueue(source).find(i => i.sourceDomain === "F")!;
    // 聚合项代表一个阶段而不是一组流水，标题不再点名标的；名称进事实行
    expect(row.title).toBe("可挂回的流水");
    expect(row.facts.join(" ")).toContain("华安创业板 50");
  });

  it("域 F：display_name 为 null 时事实行退回代码，不臆造名称", () => {
    const source = emptySource();
    source.dangling = {
      total: 7,
      group_count: 1,
      batch_count: 1,
      null_symbol: 0,
      null_trade_date: 0,
      fixable_count: 7,
      groups: [danglingGroup({ display_name: null })],
      batches: []
    } satisfies DanglingRefList;
    const row = buildReconQueue(source).find(i => i.sourceDomain === "F")!;
    expect(row.title).toBe("可挂回的流水");
    expect(row.facts.join(" ")).toContain("001982");
  });
});

/* ── 第二轮：产品名 / cash / 差异术语（owner 截图反馈） ───────────────── */
describe("队列里不再出现「只有代码」「裸 cash」「孤儿」", () => {
  function disc(over: Partial<DiscrepancyItem> = {}): DiscrepancyItem {
    return {
      id: 1,
      domain: "B",
      ledger_id: 20,
      symbol: "SH688223",
      discrepancy_type: "quantity",
      expected_value: 100,
      actual_value: 140,
      diff: 40,
      status: "pending",
      is_permanent: false,
      first_detected_at: null,
      updated_at: null,
      ...over
    };
  }

  function visibleText(items: ReturnType<typeof buildReconQueue>): string {
    return items
      .map(i => `${i.title} ${i.summary} ${i.facts.join(" ")}`)
      .join(" ");
  }

  it("后端给了 display_name 时标题是「名称 · 代码」，事实行不重复代码", () => {
    const items = buildReconQueue({
      ...emptySource(),
      discrepancies: [disc({ display_name: "××科创板基金" })]
    });
    const row = items.find(i => i.id === "disc-1");
    expect(row?.title).toBe("××科创板基金 · SH688223");
    expect(row?.facts.join(" ")).not.toContain("代码");
    expect(row?.summary).toContain("份额对不上");
  });

  it("差异卡正文只说问题，「怎么核」只在底部 stateReason 出现一次", () => {
    const build = (type: string) =>
      buildReconQueue({
        ...emptySource(),
        discrepancies: [disc({ discrepancy_type: type })]
      }).find(i => i.id === "disc-1");

    expect(build("quantity")?.summary).toBe("份额对不上。");
    const noAnchor = build("no_anchor");
    expect(noAnchor?.summary).toBe("没有可对照的流水，核对不了。");
    expect(noAnchor?.summary).not.toContain("券商对账单");
    expect(noAnchor?.stateReason).toContain("交割单");
  });

  it("没有名称时退到代码，不臆造产品名", () => {
    const items = buildReconQueue({
      ...emptySource(),
      discrepancies: [disc()]
    });
    expect(items.find(i => i.id === "disc-1")?.title).toBe("SH688223");
  });

  it("差异数字改用「券商流水应剩 / 账本现记 / 差」，不再说理论实际", () => {
    const row = buildReconQueue({
      ...emptySource(),
      discrepancies: [disc()]
    }).find(i => i.id === "disc-1");
    const facts = row?.facts.join(" ") ?? "";
    expect(facts).toContain("券商流水应剩 100 份");
    expect(facts).toContain("账本现记 140 份");
    expect(facts).toContain("差 40 份");
    expect(facts).not.toContain("理论");
    expect(facts).not.toContain("实际");
  });

  it("orphan 说人话，界面零「孤儿」", () => {
    const items = buildReconQueue({
      ...emptySource(),
      discrepancies: [disc({ domain: "C", discrepancy_type: "orphan" })]
    });
    expect(visibleText(items)).not.toContain("孤儿");
    expect(visibleText(items)).toContain("账上有这笔持仓");
  });

  it("cash 分红显示成「现金」，可见文本零裸 cash", () => {
    const cashTax: DividendTaxPendingItem = {
      symbol: "cash",
      name: "",
      account_name: "测试账户",
      year: 2026,
      status: "待核对",
      dividend_cents: 50000,
      dividend_on: "2026-06-20",
      tax_cents: 0,
      tax_on: null,
      ratio_pct: null
    };
    const items = buildReconQueue({ ...emptySource(), taxItems: [cashTax] });
    expect(visibleText(items)).toContain("现金");
    expect(visibleText(items)).not.toContain("cash");
    expect(visibleText(items)).toContain("不是一只产品");
  });
});

/**
 * 一个数据只有一个唯一入口（2026-11-14，owner 截图）。
 *
 * 被域 F 悬空组覆盖的 orphan 差异，唯一能修的地方是「修正数据 → 按流水重建持仓」；
 * 核对差异里那行点进去补录，最后一步会被后端拦下（持仓行不存在）并把人指回修正数据。
 * 所以它不进队列。**没被覆盖的 orphan 要留下**——真库 8 条持仓行还在（份额已清零），
 * 一刀切剔除等于把真差异藏起来。
 */
describe("入口唯一：域 F 覆盖的孤儿差异不进核对差异", () => {
  function orphanRow(over: Partial<DiscrepancyItem> = {}): DiscrepancyItem {
    return {
      id: 9,
      domain: "B",
      ledger_id: 20,
      symbol: "001982",
      discrepancy_type: "orphan",
      expected_value: 71.68,
      actual_value: 0,
      diff: -71.68,
      status: "pending",
      is_permanent: false,
      first_detected_at: null,
      updated_at: null,
      ...over
    };
  }

  function sourceWithOrphan(
    rows: DiscrepancyItem[],
    groups: DanglingRefGroup[]
  ): ReconQueueSource {
    return {
      ...emptySource(),
      discrepancies: rows,
      dangling: {
        total: groups.reduce((sum, g) => sum + g.txn_count, 0),
        group_count: groups.length,
        batch_count: 0,
        null_symbol: 0,
        null_trade_date: 0,
        fixable_count: 0,
        groups,
        batches: []
      }
    };
  }

  it("同键悬空组在 → 该 orphan 差异不出现在队列里", () => {
    const items = buildReconQueue(
      sourceWithOrphan([orphanRow()], [danglingGroup()])
    );
    expect(items.find(i => i.id === "disc-9")).toBeUndefined();
    // 域 F 自己的阶段项仍在（入口移到那里，不是丢掉）
    expect(items.some(i => i.sourceDomain === "F")).toBe(true);
  });

  it("域 F 没覆盖（持仓行还在、份额已清零）→ 仍留在队列里", () => {
    const items = buildReconQueue(
      sourceWithOrphan(
        [orphanRow({ symbol: "SH600103" })],
        [danglingGroup({ symbol: "001982", key: "20|001982" })]
      )
    );
    expect(items.find(i => i.id === "disc-9")?.title).toBe("SH600103");
  });

  it("同键的 quantity 差异不受影响：它的修法本来就在核对差异里", () => {
    const items = buildReconQueue(
      sourceWithOrphan(
        [orphanRow({ discrepancy_type: "quantity", diff: -40 })],
        [danglingGroup()]
      )
    );
    expect(items.find(i => i.id === "disc-9")).toBeDefined();
  });

  it("域 F 数据没加载成功（null）时不剔除任何差异：宁多显示，不静默隐藏", () => {
    const items = buildReconQueue({
      ...emptySource(),
      discrepancies: [orphanRow()]
    });
    expect(items.find(i => i.id === "disc-9")).toBeDefined();
  });
});

/**
 * 2026-11-13：不可回补组有两种成因，动作名必须分开。
 *
 * 代码齐全、只缺持仓行的组，点「补全信息」进去是一张「没有可补的字段」的死弹窗，
 * 而弹窗又把用户指回列表去「补建持仓」——两边来回踢皮球（owner 截图）。
 * 判据收在 `danglingNextStep`，队列卡的动作名必须与它一致。
 */
describe("域 F 的下一步动作与判据同源", () => {
  function danglingSource(group: DanglingRefGroup): ReconQueueSource {
    return {
      ...emptySource(),
      dangling: {
        total: group.txn_count,
        group_count: 1,
        batch_count: 1,
        null_symbol: 0,
        null_trade_date: 0,
        fixable_count: group.fixable ? group.txn_count : 0,
        groups: [group],
        batches: []
      } satisfies DanglingRefList
    };
  }

  it("代码齐、没有同标的持仓行 → 动作是「重建持仓」，不是「补全信息」", () => {
    const item = buildReconQueue(
      danglingSource(
        danglingGroup({
          fixable: false,
          live_position: null,
          block_reason:
            "同账本没有同标的的现存持仓行，无法挂回；可按流水重建持仓"
        })
      )
    ).find(i => i.sourceDomain === "F")!;

    expect(item.id).toBe("dangling-rebuild");
    // rebuild 折入 repair（场景化），不再自成任务卡
    expect(item.task).toBe("repair");
    expect(item.actionLabel).toBe("重建持仓");
    expect(item.state).toBe("incomplete");
    // 原因要说清「缺的是持仓行」，不是「缺字段」——后者会让人去填一张没有字段的表单
    expect(item.stateReason).toBe("流水完整，缺的是它对应的持仓行");
  });

  it("缺标的代码 → 动作仍是「补全信息」（补字段真的能解决）", () => {
    const item = buildReconQueue(
      danglingSource(
        danglingGroup({
          symbol: "",
          fixable: false,
          live_position: null,
          block_reason: "这批流水缺标的代码，无法判定归属"
        })
      )
    ).find(i => i.sourceDomain === "F")!;

    expect(item.id).toBe("dangling-fill");
    expect(item.task).toBe("repair");
    expect(item.actionLabel).toBe("补全信息");
    expect(item.stateReason).toBe("缺标的代码，补齐后才能判断归属");
  });

  it("已找到现存持仓 → 动作是「确认挂回」", () => {
    const item = buildReconQueue(danglingSource(danglingGroup())).find(
      i => i.sourceDomain === "F"
    )!;

    expect(item.id).toBe("dangling-reattach");
    expect(item.task).toBe("repair");
    expect(item.actionLabel).toBe("确认挂回");
    expect(item.state).toBe("ready");
  });
});

/**
 * 阶段聚合（漏斗，2026-11-13）：队列里域 F 是「每阶段一条」，不是逐组一条。
 * 钉住四件事：每阶段最多一条、count 等于各组 txn_count 之和、空阶段不产出、
 * 和式不变量（design.md:858）跨四张分诊卡仍成立。
 */
describe("域 F 按阶段聚合：每阶段一条、条数求和、空阶段不产出", () => {
  function danglingSource(groups: DanglingRefGroup[]): ReconQueueSource {
    return {
      ...emptySource(),
      dangling: {
        total: groups.reduce((sum, g) => sum + g.txn_count, 0),
        group_count: groups.length,
        batch_count: 1,
        null_symbol: 0,
        null_trade_date: 0,
        fixable_count: groups
          .filter(g => g.fixable)
          .reduce((sum, g) => sum + g.txn_count, 0),
        groups,
        batches: []
      } satisfies DanglingRefList
    };
  }

  it("三个阶段各只有一条聚合项，id 为 dangling-<stage>", () => {
    const items = buildReconQueue(
      danglingSource([
        danglingGroup(), // reattach
        danglingGroup({
          key: "20|001983",
          symbol: "001983",
          fixable: false,
          live_position: null,
          txn_count: 4,
          transactions: []
        }), // rebuild
        danglingGroup({
          key: "20|",
          symbol: "",
          fixable: false,
          live_position: null,
          txn_count: 3,
          transactions: []
        }) // fill
      ])
    ).filter(i => i.sourceDomain === "F");

    expect(items.map(i => i.id)).toEqual([
      "dangling-fill",
      "dangling-reattach",
      "dangling-rebuild"
    ]);
  });

  it("count = 该阶段各组 txn_count 之和，payload 带阶段与组清单", () => {
    const items = buildReconQueue(
      danglingSource([
        danglingGroup(), // reattach：7
        danglingGroup({ key: "20|600519", symbol: "600519", txn_count: 2 }), // reattach：2
        danglingGroup({
          key: "20|001983",
          symbol: "001983",
          fixable: false,
          live_position: null,
          txn_count: 4,
          transactions: []
        }) // rebuild：4
      ])
    );
    const reattach = items.find(i => i.id === "dangling-reattach")!;
    const rebuild = items.find(i => i.id === "dangling-rebuild")!;

    expect(reattach.count).toBe(9); // 7 + 2
    expect(reattach.payload).toEqual({
      kind: "danglingStage",
      stage: "reattach",
      groups: expect.any(Array)
    });
    if (reattach.payload.kind === "danglingStage") {
      expect(reattach.payload.groups).toHaveLength(2);
    }
    expect(rebuild.count).toBe(4);
  });

  it("某阶段没有组 → 队列里没有它的项（空阶段不渲染）", () => {
    const items = buildReconQueue(
      danglingSource([danglingGroup()]) // 只有 reattach
    ).filter(i => i.sourceDomain === "F");
    expect(items.map(i => i.id)).toEqual(["dangling-reattach"]);
  });

  it("空清单 → 域 F 一条项都不产出", () => {
    const items = buildReconQueue(danglingSource([])).filter(
      i => i.sourceDomain === "F"
    );
    expect(items).toHaveLength(0);
  });

  it("rebuild 折入 repair：所有阶段聚合项的 task 都是 repair", () => {
    const source = danglingSource([
      danglingGroup(), // reattach 7
      danglingGroup({
        key: "20|001983",
        symbol: "001983",
        fixable: false,
        live_position: null,
        txn_count: 4,
        transactions: []
      }) // rebuild 4
    ]);

    const items = buildReconQueue(source).filter(i => i.sourceDomain === "F");
    expect(items.map(i => i.task)).toEqual(["repair", "repair"]);
    expect(items.find(i => i.id === "dangling-rebuild")?.task).toBe("repair");
  });

  it("阶段内批次一致才带批次筛选；跨批次聚合不带（否则筛掉一部分组）", () => {
    const items = buildReconQueue(
      danglingSource([
        danglingGroup({ batch_id: 1 }), // 同批次 → 带 batchId
        danglingGroup({ key: "20|600519", symbol: "600519", batch_id: 3 })
      ])
    );
    const reattach = items.find(i => i.id === "dangling-reattach")!;
    expect(reattach.batchId).toBeNull();
  });

  it("reattach 聚合项进批量集合，批量件数 = 组数（2026-11-13 恢复纳入）", () => {
    const items = buildReconQueue(
      danglingSource([
        danglingGroup(), // reattach：7
        danglingGroup({ key: "20|600519", symbol: "600519", txn_count: 2 }) // reattach：2
      ])
    );
    const batchable = batchableItems(items);
    // 唯一的 reattach 聚合项可勾选；弹窗拍平 groups 后批量件数 = 组数 2
    expect(batchable.map(i => i.id)).toEqual(["dangling-reattach"]);
    const groups = batchable[0].payload;
    if (groups.kind !== "danglingStage") throw new Error("kind 漂移");
    expect(groups.groups).toHaveLength(2);
  });
});

describe("畸形 200 响应不能把整页冻在加载态", () => {
  it("清单字段被写成汇总对象时按空数组降级，不抛错", () => {
    // e2e 实测：/ghost-duplicates/ignored/ 打错桩，宽桩返回 {groups, ignored_count}
    // 被当成数组写进 ghostIgnored → buildReconQueue 的 for...of 抛错 → Vue 只报
    // warn 并把 DOM 冻在「正在检查账上记录…」。这里钉住映射层必须自保。
    const malformed = {
      ...emptySource(),
      ghostIgnored: { groups: [], ignored_count: 0 },
      taxItems: { items: [] }
    } as unknown as ReconQueueSource;

    expect(() => buildReconQueue(malformed)).not.toThrow();
    const items = buildReconQueue(malformed);
    expect(items).toEqual([]);
  });
});

describe("默认只看待确认：已核对记录不与待办混排", () => {
  /** E账户影子记录：verified = 份额差 ≤0.001 份，本来就没东西可做 */
  function eaccountRow(
    recordId: number,
    status: ReconciliationItem["status"]
  ): ReconciliationItem {
    return {
      record_id: recordId,
      symbol: "110043",
      name: "华安转债",
      source_broker: "银河证券",
      fund_manager: null,
      eaccount_quantity: 40,
      eaccount_total: 40,
      system_quantity: 40,
      diff: 0,
      status,
      attributed_to: null,
      is_ignored: status === "ignored"
    };
  }

  it("域 A：正文只说份额不一致，下一步只在底部 stateReason 出现一次", () => {
    const row = buildReconQueue({
      ...emptySource(),
      eItems: [eaccountRow(902, "pending")]
    }).find(i => i.id === "eacc-902");
    expect(row?.summary).toBe("E账户官方快照与账本里的份额不一致。");
    expect(row?.summary).not.toContain("对着快照核一下");
    expect(row?.stateReason).toBe("对着快照核一下，看以哪个为准");
  });

  /** 一条已核对（done）+ 一条未核对（judge）+ 一条待判断的持仓差异 */
  function mixedSource(): ReconQueueSource {
    const source = emptySource();
    source.eItems = [eaccountRow(901, "verified"), eaccountRow(902, "pending")];
    source.discrepancies = [
      {
        id: 7,
        domain: "B",
        ledger_id: 12,
        symbol: "127078",
        discrepancy_type: "quantity",
        expected_value: 40,
        actual_value: 30,
        diff: -10,
        status: "pending",
        is_permanent: false,
        first_detected_at: null,
        updated_at: null
      }
    ];
    return source;
  }

  it("默认分段是「待确认」", () => {
    expect(DEFAULT_QUEUE_FILTER.segment).toBe("ready");
  });

  it("segmentOf 把 done / ready / judge+incomplete 归到三档", () => {
    const items = buildReconQueue(mixedSource());
    const done = items.find(i => i.id === "eacc-901")!;
    const pending = items.find(i => i.id === "eacc-902")!;
    const disc = items.find(i => i.id === "disc-7")!;
    expect(segmentOf(done)).toBe("done");
    expect(segmentOf(pending)).toBe("judge");
    expect(segmentOf(disc)).toBe("judge");
  });

  it("「已处理」段能回看已核对项（撤销入口没被藏掉）", () => {
    const items = buildReconQueue(mixedSource());
    expect(
      filterQueue(items, { ...DEFAULT_QUEUE_FILTER, segment: "done" }).map(
        i => i.id
      )
    ).toEqual(["eacc-901"]);
  });

  it("「待核对」段收纳 judge 与 incomplete，件数与列表同源", () => {
    const items = buildReconQueue(mixedSource());
    const visible = filterQueue(items, {
      ...DEFAULT_QUEUE_FILTER,
      segment: "judge"
    });
    expect(visible.map(i => i.id)).toEqual(
      expect.arrayContaining(["eacc-902", "disc-7"])
    );
    expect(countBySegment(items, "all").judge).toBe(visible.length);
  });
});

describe("无归属阶段：队列文案跟随单组出口", () => {
  it("118001 等回填组：不写补字段/重建/删除，给核对挂回入口", () => {
    const group = danglingGroup({
      key: "20|118001",
      symbol: "118001",
      txn_count: 5,
      net_units: 0.27,
      flags: ["auto_attach_after_enrich"],
      unowned: true,
      fixable: false,
      live_position: null,
      dangling_position_ids: [],
      transactions: [
        {
          id: 1,
          txn_type: "sell",
          trade_date: "2026-04-16T00:00:00",
          confirm_date: null,
          symbol: "118001",
          quantity: 2436,
          amount: 3788.4,
          position_id: null
        }
      ]
    });
    const item = danglingStageItem("unowned", [group]);
    expect(item.id).toBe("dangling-unowned");
    expect(item.summary).toContain("核对后挂回");
    for (const forbidden of ["补上标的", "重建", "删除", "逐组处理"]) {
      expect(item.summary).not.toContain(forbidden);
    }
    expect(item.stateReason).toContain("唯一持仓");
    expect(item.actionLabel).toBe("核对并挂回");
  });

  // 2026-12-21 评审稿 §2.2：stateReason 按「通用指引 vs 特有原因」分层。
  // 卡片只显示 both；judge 态的「对着X核一下」是通用指引，只在抽屉出现。
  // 这组是回退探针：把 finish 的默认 scope 改回 both 或删掉三处 drawer 标注必红。
  describe("stateReasonScope 分层判据（卡片密度）", () => {
    it("域 B judge 态通用指引 = drawer，done 态「已处理」= both", () => {
      const mkDisc = (status: string): DiscrepancyItem => ({
        id: 1,
        domain: "B",
        ledger_id: 20,
        symbol: "SH688223",
        discrepancy_type: "quantity",
        expected_value: 100,
        actual_value: 140,
        diff: 40,
        status,
        is_permanent: false,
        first_detected_at: null,
        updated_at: null
      });
      const judge = buildReconQueue({
        ...emptySource(),
        discrepancies: [mkDisc("pending")]
      }).find(i => i.id === "disc-1");
      expect(judge?.stateReason).toContain("交割单");
      expect(judge?.stateReasonScope).toBe("drawer");

      const done = buildReconQueue({
        ...emptySource(),
        discrepancies: [mkDisc("resolved")]
      }).find(i => i.id === "disc-1");
      expect(done?.stateReason).toBe("已处理");
      expect(done?.stateReasonScope).toBe("both");
    });

    it("悬空组特有原因 = both（卡片仍要显示「为什么不能立刻处理」）", () => {
      const group = danglingGroup({
        txn_count: 2,
        net_units: 0.27,
        flags: ["auto_attach_after_enrich"]
      });
      const item = danglingStageItem("rebuild", [group]);
      expect(item.stateReason).toBe("流水完整，缺的是它对应的持仓行");
      expect(item.stateReasonScope).toBe("both");
    });
  });
});

describe("份额被流水反证并入队列（2026-12-22，用户「收到下面的队列里」）", () => {
  function shareRow(
    over: Partial<ShareIntegrityItem> = {}
  ): ShareIntegrityItem {
    return {
      position_id: 401,
      symbol: "SZ127033",
      name: "中装转2",
      ledger_id: 12,
      account_name: "测试账户",
      quantity_now: 0,
      quantity_if_recomputed: -60,
      diff: -60,
      flow_net: -60,
      flow_state: "oversold_cleared",
      adjustment_txns: [],
      remedy: { action: "verify_flows", hint: "去交易记录核对流水" },
      ...over
    };
  }

  it("构建成队列项：verify / judge，payload.kind=share，标题带产品名", () => {
    const item = buildReconQueue({
      ...emptySource(),
      shareIntegrity: [shareRow()]
    }).find(i => i.id === "share-401");
    expect(item).toBeTruthy();
    expect(item!.task).toBe("verify");
    expect(item!.state).toBe("judge");
    expect(item!.payload.kind).toBe("share");
    expect(item!.title).toContain("中装转2");
  });

  it("oversold_cleared 说「已清仓、流水仍欠份额」，动作为「去核对流水」", () => {
    const item = buildReconQueue({
      ...emptySource(),
      shareIntegrity: [shareRow()]
    }).find(i => i.id === "share-401")!;
    expect(item.summary).toContain("已清仓");
    expect(item.actionLabel).toBe("去核对流水");
    expect(item.stateReasonScope).toBe("drawer");
  });

  it("后端 hint 首句带具体份数时外显；建议改口径后收进 tip", () => {
    const item = buildReconQueue({
      ...emptySource(),
      shareIntegrity: [
        shareRow({
          remedy: {
            action: "verify_flows",
            hint: "账上已清仓，交易记录里卖出比买入多 0.2 份。系统不会照着流水替你清仓——先到「交易记录」补上缺的买入；若是卖出记多了，删掉多记的卖出。"
          }
        })
      ]
    }).find(i => i.id === "share-401")!;
    expect(item.summary).toContain("0.2 份");
    expect(item.summary).not.toContain("系统不会");
    expect(item.tip).toContain("系统不会按流水直接清仓");
    expect(item.tip).toContain("到投资轨迹");
    expect(item.stateReason).toBe(item.summary);
  });

  it("含对账补录 → facts 带计数，动作改「去核对补录流水」", () => {
    const item = buildReconQueue({
      ...emptySource(),
      shareIntegrity: [
        shareRow({
          adjustment_txns: [
            {
              id: 1,
              txn_type: "buy",
              quantity: 1,
              price: 1,
              trade_date: "2026-01-01",
              source: "reconciliation_adjustment"
            }
          ]
        })
      ]
    }).find(i => i.id === "share-401")!;
    expect(item.facts.join(" ")).toContain("笔对账补录");
    expect(item.actionLabel).toBe("去核对补录流水");
  });

  it("三个数字诊断都在 facts（账上 / 按流水 / 差），不铺流水行", () => {
    const item = buildReconQueue({
      ...emptySource(),
      shareIntegrity: [shareRow()]
    }).find(i => i.id === "share-401")!;
    const facts = item.facts.join(" ");
    expect(facts).toContain("账上");
    expect(facts).toContain("按流水");
    expect(facts).toContain("差");
    // 列表要密度：卡片 facts 里不出现流水明细（完整流水只在抽屉）
    expect(item.payload.kind).toBe("share");
  });
});

describe("同产品多持仓卡片带账户/账本标识（2026-12-22 #3958）", () => {
  function dividendRow(
    over: Partial<DividendEvidenceItem> = {}
  ): DividendEvidenceItem {
    return {
      position_id: 401,
      symbol: "017194",
      name: "银华瑞和混合C",
      asset_type: "fund",
      ledger_id: 12,
      account_name: "天天基金",
      quantity_now: 100,
      dividend_count: 1,
      first_dividend_date: "2026-01-02",
      first_buy_date: "2026-01-10",
      reason: "dividend_before_buy",
      recomputable: true,
      remedy: { action: "recompute", hint: "重新计算" },
      ...over
    };
  }

  function shareRow(
    over: Partial<ShareIntegrityItem> = {}
  ): ShareIntegrityItem {
    return {
      position_id: 401,
      symbol: "017194",
      name: "银华瑞和混合C",
      ledger_id: 12,
      account_name: "天天基金",
      quantity_now: 0,
      quantity_if_recomputed: -10,
      diff: -10,
      flow_net: -10,
      flow_state: "oversold_cleared",
      adjustment_txns: [],
      remedy: { action: "verify_flows", hint: "去交易记录核对流水" },
      ...over
    };
  }

  it("同产品两个不同持仓 → 分红卡带账户且可被账本名搜索命中", () => {
    const items = buildReconQueue({
      ...emptySource(),
      dividendEvidence: [
        dividendRow(),
        dividendRow({
          position_id: 402,
          ledger_id: 15,
          account_name: "支付宝"
        })
      ]
    });
    expect(items).toHaveLength(2);
    const first = items.find(i => i.id === "dividend-401")!;
    const second = items.find(i => i.id === "dividend-402")!;
    expect(first.facts[0]).toBe("账户 天天基金");
    expect(second.facts[0]).toBe("账户 支付宝");
    const byKeyword = (keyword: string) =>
      filterQueue(items, {
        ...DEFAULT_QUEUE_FILTER,
        segment: "judge",
        keyword
      }).map(i => i.id);
    expect(byKeyword("天天基金")).toEqual(["dividend-401"]);
    expect(byKeyword("支付宝")).toEqual(["dividend-402"]);
  });

  it("单持仓卡不追加账户 fact，避免重复冗长", () => {
    const item = buildReconQueue({
      ...emptySource(),
      dividendEvidence: [dividendRow()]
    }).find(i => i.id === "dividend-401")!;
    expect(item.facts.join(" ")).not.toContain("账户 天天基金");
  });

  it("同一持仓拆成分红卡与份额卡不算多持仓，不追加账户", () => {
    const items = buildReconQueue({
      ...emptySource(),
      dividendEvidence: [dividendRow()],
      shareIntegrity: [shareRow()]
    });
    expect(items).toHaveLength(2);
    for (const item of items) {
      expect(item.facts.join(" ")).not.toContain("账户 天天基金");
    }
  });

  it("份额卡同产品多持仓同样带账户；账本名缺失降级为账本编号", () => {
    const items = buildReconQueue({
      ...emptySource(),
      shareIntegrity: [
        shareRow(),
        shareRow({
          position_id: 402,
          ledger_id: 15,
          account_name: null
        })
      ]
    });
    expect(items.find(i => i.id === "share-401")!.facts[0]).toBe(
      "账户 天天基金"
    );
    const fallback = items.find(i => i.id === "share-402")!;
    expect(fallback.facts[0]).toBe("账本编号 15");
    expect(fallback.searchText).toContain("账本编号 15");
  });
});

/**
 * 补建已清仓持仓历史（#3962 / 2026-12-31）：原首屏常驻卡并入「已处理」段。
 * 钉住：done 段一条一项、可撤销时给撤销口、不可撤销时带后端原因、不进 ready/judge 计数。
 */
describe("补建已清仓持仓历史并入「已处理」段", () => {
  const base = {
    log_id: 88,
    position_id: 501,
    ledger_id: 12,
    ledger_name: "同花顺",
    symbol: "001982",
    name: "国泰现金宝",
    txn_count: 7,
    cleared_at: "2026-12-20",
    created_at: "2026-12-22T20:11:48",
    reason: null,
    undoable: true,
    undo_block_reason: null
  };

  it("可撤销项落在 done 段，带操作编号与账本，动作是「查看并撤销」", () => {
    const items = buildReconQueue({
      ...emptySource(),
      settleHistory: [base]
    });
    expect(items).toHaveLength(1);
    const item = items[0];
    expect(item.id).toBe("settle-88");
    expect(item.state).toBe("done");
    expect(segmentOf(item)).toBe("done");
    expect(item.task).toBe("repair");
    expect(item.sourceLabel).toBe("清仓补建");
    expect(item.actionLabel).toBe("查看并撤销");
    expect(item.count).toBe(7);
    expect(item.facts.join(" ")).toContain("操作编号 #88");
    expect(item.facts.join(" ")).toContain("同花顺");
    // 日期统一到日：清仓日与操作时间都不带时分秒
    expect(item.facts.join(" ")).toContain("清仓日 2026-12-20");
    expect(item.facts.join(" ")).toContain("操作时间 2026-12-22");
    expect(item.facts.join(" ")).not.toContain("20:11:48");
    expect(item.payload.kind).toBe("settleCleared");
    const counts = countBySegment(items, "all");
    expect(counts.ready).toBe(0);
    expect(counts.judge).toBe(0);
    expect(counts.done).toBe(1);
  });

  it("旧日志 cleared_at 带时分秒时也统一成日期", () => {
    const item = buildReconQueue({
      ...emptySource(),
      settleHistory: [{ ...base, cleared_at: "2026-01-26 00:00:00.000000" }]
    })[0];
    expect(item.facts.join(" ")).toContain("清仓日 2026-01-26");
    expect(item.facts.join(" ")).not.toContain("00:00");
  });

  it("不可撤销项带后端原因，不再给撤销口", () => {
    const item = buildReconQueue({
      ...emptySource(),
      settleHistory: [
        { ...base, undoable: false, undo_block_reason: "期间动过持仓" }
      ]
    })[0];
    expect(item.actionLabel).toBe("查看记录");
    expect(item.stateReason).toContain("无法撤销：期间动过持仓");
  });
});
