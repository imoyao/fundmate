import { beforeEach, describe, expect, it, vi } from "vitest";

/**
 * 补码抽屉接入「名称猜测」的三条不变量（2026-12-19）。
 *
 * 猜测是**锦上添花**：它的价值在「账单名与库内标准名写法不同、普通搜索搜不到」，
 * 而它的风险是「把用户带到错的份额上」。故这里钉住：
 * 1. 猜测候选只是**列表项**，绝不自动写码（写码仍只走 applyMatch → bindRows）；
 * 2. 猜测失败 / 上游不可用时**静默降级**为普通搜索结果，不弹错、不打断补码；
 * 3. 普通搜索已有像样命中时，猜测排后面；只搜出不相关结果时排前面。
 */

vi.mock("@/composables/useNavCache", () => ({
  navCache: { getNavs: vi.fn().mockResolvedValue({}) }
}));

// 单测跑在 node 环境（无 DOM），ElMessage 会去摸 document。这里只关心「是否提示」，
// 故整体替身——顺带让「搜索失败必须提示」变成可断言的调用记录。
// 必须用 vi.hoisted：vi.mock 的工厂会被提升到文件顶部，普通顶层 const 那时还没初始化。
const { warning, success, info } = vi.hoisted(() => ({
  warning: vi.fn(),
  success: vi.fn(),
  info: vi.fn()
}));
vi.mock("element-plus", () => ({
  ElMessage: { warning, success, info }
}));

const { searchAssets, guessFundCodes, rememberProductAliases } = vi.hoisted(
  () => ({
    searchAssets: vi.fn(),
    guessFundCodes: vi.fn(),
    rememberProductAliases: vi.fn()
  })
);

vi.mock("@/api/search", () => ({
  searchAssets: (...args: unknown[]) => searchAssets(...args)
}));

vi.mock("@/api/importer", () => ({
  rememberProductAliases: (...args: unknown[]) =>
    rememberProductAliases(...args),
  guessFundCodes: (...args: unknown[]) => guessFundCodes(...args)
}));

import { nextTick, ref } from "vue";

import { useFundMatchDrawer } from "../useFundMatchDrawer";
import type { PreviewRow } from "../previewRow";

function row(overrides: Partial<PreviewRow> = {}): PreviewRow {
  return {
    _rowKey: `row_${Math.random().toString(36).slice(2)}`,
    name: "平安短债债券E",
    symbol: "",
    type: "fund",
    trade_date: "2026-06-10",
    amount: 3000,
    quantity: 0,
    price: 0,
    ...overrides
  } as PreviewRow;
}

async function makeDrawer(rows: PreviewRow[]) {
  // 抽屉列表只在 `isOpen` false→true 时同步（watch 不 immediate），
  // 故测试必须真实走一次「打开」——否则 cardViews 为空，断言会误判成「没补候选」。
  const open = ref(false);
  const drawer = useFundMatchDrawer({
    missingFundNames: () => [{ name: "平安短债债券E", count: 1 }],
    previewData: () => rows,
    onChanged: () => {},
    isOpen: () => open.value
  });
  open.value = true;
  await nextTick();
  return drawer;
}

/** 普通搜索结果（聚合端点） */
const found = (code: string, name: string) => ({
  code,
  name,
  asset_type: "fund",
  market: "",
  venue: ""
});

beforeEach(() => {
  searchAssets.mockReset();
  guessFundCodes.mockReset();
  rememberProductAliases.mockReset();
  rememberProductAliases.mockResolvedValue({ data: {} });
  warning.mockClear();
  success.mockClear();
  info.mockClear();
});

describe("猜测候选：只作列表项，绝不自动写码", () => {
  it("搜索后只填候选列表，行上的 symbol 保持空缺", async () => {
    const rows = [row()];
    searchAssets.mockResolvedValue({ data: [] });
    guessFundCodes.mockResolvedValue({
      data: {
        guesses: {
          平安短债债券E: [
            {
              code: "005756",
              name: "平安短债E",
              score: 0.95,
              gap: 0.4,
              confident: true,
              source: "local"
            }
          ]
        }
      }
    });

    const drawer = await makeDrawer(rows);
    await drawer.searchFund("平安短债债券E", "平安短债债券E");

    const results = drawer.cardViews.value[0].results;
    expect(results.map(item => item.code)).toContain("005756");
    expect(results[0].extra?.guess).toBe("suggest");
    expect(rows[0].symbol, "猜测不得自动写码").toBe("");
    expect(drawer.cardViews.value[0].matched).toBeNull();
  });

  it("confident=false 的候选只标 candidate，不画「建议」", async () => {
    searchAssets.mockResolvedValue({ data: [] });
    guessFundCodes.mockResolvedValue({
      data: {
        guesses: {
          平安短债债券E: [
            {
              code: "015040",
              name: "国泰国证食品饮料行业C",
              score: 1,
              gap: 0,
              confident: false,
              source: "local"
            }
          ]
        }
      }
    });

    const drawer = await makeDrawer([row()]);
    await drawer.searchFund("平安短债债券E", "平安短债债券E");
    expect(drawer.cardViews.value[0].results[0].extra?.guess).toBe("candidate");
  });
});

describe("猜测失败：静默降级，不打断补码", () => {
  it("猜测请求抛错时保留普通搜索结果，且不抛给调用方", async () => {
    searchAssets.mockResolvedValue({ data: [found("005756", "平安短债E")] });
    guessFundCodes.mockRejectedValue(new Error("网络炸了"));

    const drawer = await makeDrawer([row()]);
    await expect(
      drawer.searchFund("平安短债债券E", "平安短债债券E")
    ).resolves.toBeUndefined();

    const card = drawer.cardViews.value[0];
    expect(card.results.map(item => item.code)).toEqual(["005756"]);
    expect(card.searched, "普通搜索成功仍算搜过").toBe(true);
  });

  it("上游无候选（guesses 缺该名称）时保持原结果不变", async () => {
    searchAssets.mockResolvedValue({ data: [found("005756", "平安短债E")] });
    guessFundCodes.mockResolvedValue({ data: { guesses: {} } });

    const drawer = await makeDrawer([row()]);
    await drawer.searchFund("平安短债债券E", "平安短债债券E");
    expect(drawer.cardViews.value[0].results.map(i => i.code)).toEqual([
      "005756"
    ]);
  });

  it("普通搜索本身失败仍走原错误路径（猜测不掩盖搜索故障）", async () => {
    searchAssets.mockRejectedValue(new Error("500"));
    const drawer = await makeDrawer([row()]);
    await drawer.searchFund("平安短债债券E", "平安短债债券E");

    const card = drawer.cardViews.value[0];
    expect(card.results).toEqual([]);
    expect(card.searched, "搜索失败不得置「搜过」").toBe(false);
    expect(warning).toHaveBeenCalledTimes(1);
  });
});

describe("猜测候选的排位", () => {
  it("普通搜索只返回不相关结果 → 猜测排在最前面", async () => {
    searchAssets.mockResolvedValue({
      data: [found("000001", "华夏成长混合A"), found("000014", "华夏债券C")]
    });
    guessFundCodes.mockResolvedValue({
      data: {
        guesses: {
          平安短债债券E: [
            {
              code: "005756",
              name: "平安短债E",
              score: 0.95,
              gap: 0.4,
              confident: true,
              source: "eastmoney"
            }
          ]
        }
      }
    });

    const drawer = await makeDrawer([row()]);
    await drawer.searchFund("平安短债债券E", "平安短债债券E");
    expect(drawer.cardViews.value[0].results[0].code).toBe("005756");
  });

  it("普通搜索已命中同一只 → 猜测排在后面，不挤掉精确结果", async () => {
    searchAssets.mockResolvedValue({
      data: [found("005756", "平安短债债券E")]
    });
    guessFundCodes.mockResolvedValue({
      data: {
        guesses: {
          平安短债债券E: [
            {
              code: "006851",
              name: "平安中短债债券E",
              score: 0.85,
              gap: 0.2,
              confident: true,
              source: "local"
            }
          ]
        }
      }
    });

    const drawer = await makeDrawer([row()]);
    await drawer.searchFund("平安短债债券E", "平安短债债券E");
    expect(drawer.cardViews.value[0].results[0].code).toBe("005756");
  });

  it("猜测候选与普通搜索结果同码时去重，不出现两次", async () => {
    searchAssets.mockResolvedValue({
      data: [found("005756", "平安短债债券E")]
    });
    guessFundCodes.mockResolvedValue({
      data: {
        guesses: {
          平安短债债券E: [
            {
              code: "005756",
              name: "平安短债E",
              score: 0.95,
              gap: 0.4,
              confident: true,
              source: "local"
            }
          ]
        }
      }
    });

    const drawer = await makeDrawer([row()]);
    await drawer.searchFund("平安短债债券E", "平安短债债券E");
    const codes = drawer.cardViews.value[0].results.map(item => item.code);
    expect(codes.filter(code => code === "005756")).toHaveLength(1);
  });
});

describe("连续搜索的竞态", () => {
  it("旧请求后返回时不覆盖新关键字的结果", async () => {
    // 真实触发：用户在 el-select 里连续敲字，remote 搜索连续发两次，
    // 旧请求先发但后返回。没有序号闸时旧候选会盖掉新关键字的结果。
    let releaseOld!: (value: unknown) => void;
    const oldSearch = new Promise(resolve => {
      releaseOld = resolve;
    });
    let call = 0;
    searchAssets.mockImplementation(async () => {
      call += 1;
      if (call === 1) return oldSearch;
      return { data: [found("005756", "平安短债债券E")] };
    });
    guessFundCodes.mockResolvedValue({ data: { guesses: {} } });

    const drawer = await makeDrawer([row()]);
    const first = drawer.searchFund("平安", "平安短债债券E");
    await drawer.searchFund("平安短债债券E", "平安短债债券E");
    releaseOld({ data: [found("999999", "上一轮旧结果")] });
    await first;

    const codes = drawer.cardViews.value[0].results.map(item => item.code);
    expect(codes).toEqual(["005756"]);
  });

  it("旧请求失败时不把新关键字的 searched 标成 false", async () => {
    let rejectOld!: (reason: unknown) => void;
    const oldSearch = new Promise((_, reject) => {
      rejectOld = reject;
    });
    let call = 0;
    searchAssets.mockImplementation(async () => {
      call += 1;
      if (call === 1) return oldSearch;
      return { data: [found("005756", "平安短债债券E")] };
    });
    guessFundCodes.mockResolvedValue({ data: { guesses: {} } });

    const drawer = await makeDrawer([row()]);
    const first = drawer.searchFund("平安", "平安短债债券E");
    await drawer.searchFund("平安短债债券E", "平安短债债券E");
    rejectOld(new Error("旧请求超时"));
    await first;

    const card = drawer.cardViews.value[0];
    expect(card.results.map(item => item.code)).toEqual(["005756"]);
    expect(card.searched, "新关键字的「已搜过」不得被旧请求清掉").toBe(true);
  });
});
