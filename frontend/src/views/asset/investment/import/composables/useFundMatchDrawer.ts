/**
 * 「匹配产品代码」抽屉的状态机（唯一实现：搜索 / 绑定 / 换码 / 撤回 / 手填）。
 *
 * ## 为什么抽成 composable
 * 抽屉要同时管六件事：远程搜索、按产品名分组、写码与品类分流、补码前快照、
 * 换码 / 撤回、"哪些卡片该显示成什么态"。这些全塞在 `.vue` 里时，组件被
 * `check_vue_size`（阈值 400 行）判红，而拆出来的第一版又只拆模板不拆状态，
 * 结果父子两份 `matchedMap` 各说各话。故状态只能有一份，且必须与视图无关。
 *
 * ## 三条不变量（改动前先读）
 * 1. **卡片只增不减**：产品补上码后就不再是缺码行，若列表跟着 `missingFundNames`
 *    收缩，卡片会当场消失——"换一个 / 撤回"两段 UI 永远不可达（#3625）。
 * 2. **快照只拍一次**：A 换成 C 再撤回，要回到最初（`UNKNOWN` / 空串 / bank_wealth），
 *    而不是回到上一个错选的 A。
 * 3. **不自动关闭**：一批缺码里总有搜不到、要手填的产品，一次补不完是常态；
 *    自动关会把"还没处理完"的卡片连同入口一起收走（#3625）。
 *
 * 边界：本模块只读写预览行与抽屉自身状态，不碰向导（选中集 / 撤销栈 / 面板
 * 开合仍归 `useImportWizard`），变化通过 `onChanged` 回调通知。
 */

import { computed, reactive, ref, watch, type ComputedRef } from "vue";
import { ElMessage } from "element-plus";

import { rememberProductAliases, guessFundCodes } from "@/api/importer";
import type { FundCodeGuess } from "@/api/importer";
import { searchAssets } from "@/api/search";
import type { AssetSearchResult } from "@/api/search";

import {
  fillNavForRows,
  restoreCodeBinding,
  setRowsCode,
  setRowsProductType,
  snapshotCodeBinding,
  type CodeBindingSnapshot
} from "./codeBinding";
import { isMissingCode } from "./previewPredicates";
import type { PreviewRow } from "./previewRow";
import {
  defaultPortfolioCode,
  hasPlausibleNameMatch,
  manualCodeError,
  normalizeManualCode,
  portfolioCodeError
} from "./matchHints";

export interface MissingItem {
  name: string;
  count: number;
}

/** 一张卡片的一条匹配记录（`manual` = 手填，没有名录名称；`portfolio` = 记为组合） */
export interface MatchedInfo {
  code: string;
  name: string;
  applied: number;
  manual: boolean;
  portfolio: boolean;
}

/** 手填态的模式：填普通代码 / 记为投顾组合（占位、校验、后果说明都不同） */
export type ManualMode = "code" | "portfolio";

/** 卡片视图模型：子组件只吃这个，不再自己算状态 */
export interface MatchCardView {
  name: string;
  count: number;
  matched: MatchedInfo | null;
  rebinding: boolean;
  keyword: string;
  results: AssetSearchResult[];
  loading: boolean;
  searched: boolean;
  manualOpen: boolean;
  manualMode: ManualMode;
  manualCode: string;
}

export interface UseFundMatchDrawerOptions {
  /** 缺码产品分组（打开抽屉时并入卡片列表） */
  missingFundNames: () => MissingItem[];
  /** 预览行（写码 / 快照 / 回填都直接改这些行对象） */
  previewData: () => PreviewRow[];
  /** 数据变了（父级要刷新选中集与草稿） */
  onChanged: () => void;
  /** 抽屉是否可见（由父级 v-model 提供） */
  isOpen: () => boolean;
}

/** 匹配抽屉接纳的品类：基金（nav）+ 银行理财/养老保障/资管/投顾组合（balance）。
 *  聚合搜索还会返回股票/指数等，缺码行不该被绑到那些品类上，故在此收窄。 */
const MATCHABLE_ASSET_TYPES = new Set([
  "fund",
  "money_fund",
  "bank_wealth",
  "portfolio"
]);

/** balance 记账品类：无净值可回填、类型分流写 balance 口径（#3647 加入组合） */
const BALANCE_PRODUCT_TYPES = new Set(["bank_wealth", "portfolio"]);

export function useFundMatchDrawer(opts: UseFundMatchDrawerOptions) {
  // 搜索状态
  const searchResults = reactive<Record<string, AssetSearchResult[]>>({});
  const searchLoading = reactive<Record<string, boolean>>({});
  const searchInputs = reactive<Record<string, string>>({});
  // 「这次真的搜过并拿到结果」——与「刚打开、搜索框还预填着产品名」区分开。
  // 不区分就会一进抽屉就满屏「未搜到」，把「什么都没发生」说成「搜过了没有」。
  const searchedNames = reactive<Record<string, boolean>>({});

  // 已匹配状态: { 产品名 → 匹配到的产品 + 应用行数 }
  const matchedMap = reactive<Record<string, MatchedInfo | null>>({});

  /**
   * 补码前快照（按产品名）。撤回要回到「从没匹配过」的样子——原值可能是
   * 字面量 `UNKNOWN`、也可能是空串，品类还可能是匹配时改过银行理财。
   * 只在**第一次**匹配前拍一次：A 换成 C 再撤回，应当回到最初而不是回到 A。
   */
  const origins = reactive<Record<string, CodeBindingSnapshot[]>>({});

  /**
   * 「换码中」标：卡片切回搜索态，但 `matchedMap` 里的旧码**必须留着**。
   *
   * 早先把这两件事合成一个「删 matchedMap」动作，结果换码时算不出
   * `previousCode`，目标行判定成空集、新码根本写不进去（真机实测：
   * 换成 A 类后行上还是 C 类）。两个状态分开，各管一件事。
   */
  const rebinding = reactive<Record<string, boolean>>({});

  // 手填态：搜不到的产品只能填代码（银行理财 / 养老保障 / 私募不在名录里），
  // 或走「记为投顾组合」（#3647）。manualMode 区分两种态：占位 / 校验 / 文案各自一套。
  const manualOpen = reactive<Record<string, boolean>>({});
  const manualInputs = reactive<Record<string, string>>({});
  const manualModes = reactive<Record<string, ManualMode>>({});

  /**
   * 抽屉自己的列表（#3625）。
   *
   * 不能直接用 `missingFundNames`：这些行补上码之后就不再是缺码行，产品会当场
   * 从缺码清单里消失，卡片跟着消失——于是「已匹配 / 换一个 / 撤回」这段 UI
   * 永远不可达，A/C 类点错就再也改不回来。所以列表在打开时快照、只增不减。
   */
  const items = ref<MissingItem[]>([]);

  const allMatched = computed(
    () => items.value.length > 0 && items.value.every(i => matchedMap[i.name])
  );

  const unmatchedCount = computed(
    () => items.value.filter(i => !matchedMap[i.name]).length
  );

  const cardViews: ComputedRef<MatchCardView[]> = computed(() =>
    items.value.map(item => ({
      name: item.name,
      count: item.count,
      matched: matchedMap[item.name] ?? null,
      rebinding: !!rebinding[item.name],
      keyword: searchInputs[item.name] ?? "",
      results: searchResults[item.name] ?? [],
      loading: !!searchLoading[item.name],
      searched: !!searchedNames[item.name],
      manualOpen: !!manualOpen[item.name],
      manualMode: manualModes[item.name] ?? "code",
      manualCode: manualInputs[item.name] ?? ""
    }))
  );

  /**
   * 把「猜测候选」转成候选列表项（`AssetSearchResult` 形状，复用既有渲染与写码路径）。
   *
   * 为什么不新开一套候选类型：`el-option` 的渲染、`applyMatch` 的品类分流、
   * A/C 类 chip 都建立在 `AssetSearchResult` 上；猜测候选只是**多一个来源**，
   * 换个类型会让这些逻辑各写两遍。`asset_type` 固定 `fund`——猜测只覆盖公募基金，
   * 银行理财 / 投顾组合不在基金索引里（它们仍走手填与「记为组合」）。
   */
  function guessToResult(
    guess: FundCodeGuess,
    level: "suggest" | "candidate"
  ): AssetSearchResult {
    return {
      code: guess.code,
      name: guess.name,
      asset_type: "fund",
      market: "",
      venue: "",
      extra: { guess: level }
    };
  }

  /**
   * 名称猜测：给普通搜索结果**补一路候选**（`POST /api/importers/guess-codes/`）。
   *
   * 三条边界（改动前先读）：
   * 1. **不替代普通搜索**：聚合搜索能查到银行理财、投顾组合与精确代码，
   *    猜测只覆盖公募基金名称，故两者是**并集**而不是二选一；
   * 2. **不自动落库**：候选只是列表项，用户点选才走 `applyMatch`（默认不勾选、
   *    可改，owner 2026-12-18 裁定）。`confident` 只决定画不画「建议」chip；
   * 3. **失败即静默降级**：猜测是锦上添花，网络失败时保留普通搜索结果、
   *    不弹错误提示——否则用户会以为「搜索坏了」，而实际只是增强没生效。
   *
   * `keyword` 必须由调用方传入，**不读 `searchInputs`**：输入框在请求期间可能
   * 已被用户改成下一个关键字，读了会把旧结果按新关键字排序。
   */
  async function attachGuesses(
    keyword: string,
    results: AssetSearchResult[]
  ): Promise<AssetSearchResult[]> {
    if (!keyword) return results;
    let guesses: FundCodeGuess[];
    try {
      const res = await guessFundCodes([keyword]);
      guesses = res?.data?.guesses?.[keyword] ?? [];
    } catch {
      return results; // 增强失败：保持普通搜索结果，不打断补码
    }
    if (!guesses.length) return results;

    const existing = new Set(results.map(item => item.code));
    const extra = guesses
      .filter(guess => !existing.has(guess.code))
      .map(guess =>
        guessToResult(guess, guess.confident ? "suggest" : "candidate")
      );
    if (!extra.length) return results;

    // 排位：普通搜索已有像样命中 → 猜测排后面（不挤掉精确结果）；
    // 只搜出一堆不够像的 → 猜测排前面（用户省去翻找）。判据见 hasPlausibleNameMatch。
    const plausible = hasPlausibleNameMatch(
      results.map(item => item.name),
      keyword
    );
    return plausible ? [...results, ...extra] : [...extra, ...results];
  }

  /**
   * 搜索序号（按产品名）。`el-select` 的 remote 搜索是连续触发的，
   * 两次请求返回顺序不保证——没有这道闸时，先发出的旧请求后到，
   * 会把用户刚输入的关键字的结果覆盖成上一轮候选。
   */
  const searchSeq: Record<string, number> = {};

  // 搜索产品（聚合端点：本地基金 + 银行理财目录），并补一路名称猜测
  async function searchFund(keyword: string, fundName: string) {
    searchInputs[fundName] = keyword;
    const seq = (searchSeq[fundName] = (searchSeq[fundName] ?? 0) + 1);
    if (!keyword || keyword.length < 1) {
      searchResults[fundName] = [];
      searchLoading[fundName] = false;
      return;
    }
    searchLoading[fundName] = true;
    try {
      const res = await searchAssets(keyword);
      if (searchSeq[fundName] !== seq) return; // 已被更新的关键字取代
      const found = (res?.data ?? []).filter(item =>
        MATCHABLE_ASSET_TYPES.has(item.asset_type)
      );
      // 只有「请求成功返回」才算搜过。失败时不置位，否则会对用户说
      // 「不在名录里」——而实际是搜索坏了，两者处理方式完全不同。
      searchedNames[fundName] = true;
      const merged = await attachGuesses(keyword, found);
      if (searchSeq[fundName] !== seq) return; // 猜测期间用户又改了关键字
      searchResults[fundName] = merged;
    } catch {
      if (searchSeq[fundName] !== seq) return;
      searchResults[fundName] = [];
      searchedNames[fundName] = false;
      ElMessage.warning("搜索失败，请稍后重试");
    } finally {
      // 只有最新一轮才关 loading：旧请求结束不能把新一轮的 loading 提前清掉。
      if (searchSeq[fundName] === seq) searchLoading[fundName] = false;
    }
  }

  /**
   * 合并一次点选里的向导刷新（#3643 后续 乐观更新）。
   *
   * 抽屉里的成功态（`matchedMap`）同步落定、立刻可渲染；但 `onChanged` 触发的是
   * 整表数组替换 + 全量选中集重算，同步跑完会把「点选 → 成功态」的第一帧一起
   * 挡住（表越大越卡）。推到下一轮事件循环：浏览器先画成功态，再做重活。
   * 同一次动作里绑定与净值回填都会通知（回填命中缓存时几乎同时到达），合并成一次。
   */
  let changeTimer: ReturnType<typeof setTimeout> | null = null;
  function notifyChangedSoon() {
    if (changeTimer) return;
    changeTimer = setTimeout(() => {
      changeTimer = null;
      opts.onChanged();
    }, 0);
  }

  /**
   * 目标行 = 同名且「仍缺码」或「正绑着上一次选的码」。
   * 只认缺码行会让「A 换成 C」写不进去——换码时这些行已经有码了。
   */
  function targetRowsOf(fundName: string): PreviewRow[] {
    const previousCode = matchedMap[fundName]?.code;
    return opts
      .previewData()
      .filter(
        row =>
          (row.name ?? "").trim() === fundName &&
          (isMissingCode(row) ||
            (!!previousCode && row.symbol === previousCode))
      );
  }

  /**
   * 写码的唯一入口（搜索绑定与手填共用），返回应用行数；0 = 没有可改的行。
   *
   * `productType` 为 `null` 表示不改品类（手填不知道品类，保持原样）。
   */
  function bindRows(
    fundName: string,
    code: string,
    displayName: string,
    productType: string | null,
    manual: boolean,
    portfolio = false
  ): number | null {
    const targetRows = targetRowsOf(fundName);
    if (!targetRows.length) {
      ElMessage.warning(`「${fundName}」已没有需要补码的记录`);
      return null;
    }

    // 只在第一次匹配前拍快照：换码后撤回要回到「从没匹配过」，
    // 而不是回到上一个错选的 A 类。
    if (!origins[fundName]) origins[fundName] = snapshotCodeBinding(targetRows);

    // 写码与作废指纹走同一实现（见 codeBinding.ts）
    setRowsCode(targetRows, code);
    if (productType) setRowsProductType(targetRows, productType);

    // 先落「已匹配」态并刷新向导。净值回填走网络（JSONP），弱网下可能挂很久；
    // 若把成功态压在 await 后面，用户点完选项只会看到输入框变了、卡片没反应。
    matchedMap[fundName] = {
      code,
      name: displayName,
      applied: targetRows.length,
      manual,
      portfolio
    };
    delete rebinding[fundName];
    delete manualOpen[fundName];
    delete manualInputs[fundName];
    delete manualModes[fundName];
    notifyChangedSoon();

    // #3643 后续 确认即记忆：用户刚确认的「名称 → 代码」立即异步写回别名表（不 await）。
    // 不能只等 commit 写回：补码行常因缺净值/缺数量默认不勾选，永不进入本次提交，
    // 下次重新解析又会显示未匹配。写成失败只损失下次自动命中，不影响本次补码。
    void rememberProductAliases([
      {
        name: fundName,
        symbol: code,
        asset_type: productType || targetRows[0]?.type || "fund",
        source: "import_drawer"
      }
    ]).catch(() => {});

    // 净值 / 份额回填是后续补强：写完再刷一次向导，让依赖价格的行回到可勾选态。
    // balance 品类（银行理财 / 养老保障 / 投顾组合）没有净值可取，跳过——否则会
    // 白打一轮网络再把行标成「缺净值」，反而把正确的余额口径弄脏。
    if (!productType || !BALANCE_PRODUCT_TYPES.has(productType)) {
      void fillNavForRows(targetRows).then(() => notifyChangedSoon());
    }
    return targetRows.length;
  }

  /** 应用搜索结果（首次绑定与「换一个」共用） */
  function applyMatch(fundName: string, code: string) {
    const selected = (searchResults[fundName] || []).find(f => f.code === code);
    if (!selected) return;

    // 品类分流：balance 品类（银行理财/养老保障/投顾组合）走 balance（份额恒 0、
    // 市值靠金额），不改 type 会让后端落库按 nav 判、直接 ValueError（见
    // bank-wealth 导入口径文档；组合同判据见 position_buy_command._BALANCE_ONLY）。
    // 反向也要管：balance 候选换成基金候选时把 type 还原，否则余额口径带进基金行。
    const isBalance = BALANCE_PRODUCT_TYPES.has(selected.asset_type);
    const applied = bindRows(
      fundName,
      selected.code,
      selected.name,
      isBalance ? selected.asset_type : "fund",
      false
    );
    if (applied === null) return;
    ElMessage.success(
      `已为「${fundName}」匹配 ${selected.code}，应用 ${applied} 条` +
        (isBalance ? "；按余额记账，市值需手动更新" : "")
    );
  }

  /**
   * 手填代码：搜不到的产品（银行理财 / 养老保障 / 私募）**唯一**的出口。
   *
   * 不做名录校验（这正是这条路存在的理由），但结构性校验必须严：`UNKNOWN`
   * 会被 `isMissingCode` 继续判成缺码，让用户误以为已经补过。
   */
  function confirmManual(fundName: string) {
    const raw = manualInputs[fundName] ?? "";
    const isPortfolio = (manualModes[fundName] ?? "code") === "portfolio";
    const error = isPortfolio ? portfolioCodeError(raw) : manualCodeError(raw);
    if (error) {
      ElMessage.warning(error);
      return;
    }
    const code = normalizeManualCode(raw);
    if (isPortfolio) {
      // 记为投顾组合（#3647）：本地自建身份，type 改 portfolio 走 balance 落库
      const applied = bindRows(
        fundName,
        code,
        fundName,
        "portfolio",
        true,
        true
      );
      if (applied === null) return;
      ElMessage.success(
        `「${fundName}」已记为投顾组合（${code}），应用 ${applied} 条；按余额记账，市值可手动更新`
      );
      return;
    }
    const applied = bindRows(fundName, code, fundName, null, true);
    if (applied === null) return;
    ElMessage.success(
      `已手填「${fundName}」的代码，应用 ${applied} 条；该代码未经名录校验`
    );
  }

  /**
   * 「换一个」：只把卡片切回可输入态，**不动行上的码**。
   *
   * 点错 A/C 类时用户通常要先看清正确那个再决定；提前清码会让表格里的码闪空，
   * 中途放弃还会白白丢掉上一次的选择。真正改值发生在下一次 applyMatch。
   *
   * 手填的记录回到手填态（预置原码），否则回到搜索态并预置一次搜索——
   * 把 A/C 类并列摆出来，而不是让用户从空白框重新敲。
   */
  function startRebind(fundName: string) {
    const current = matchedMap[fundName];
    rebinding[fundName] = true;
    if (current?.manual) {
      manualOpen[fundName] = true;
      manualModes[fundName] = current.portfolio ? "portfolio" : "code";
      manualInputs[fundName] = current.code;
      return;
    }
    searchInputs[fundName] = current?.name ?? fundName;
    if (current?.name) void searchFund(current.name, fundName);
  }

  /** 打开手填态（已有手填记录时预置原码，便于改错） */
  function openManual(fundName: string) {
    const current = matchedMap[fundName];
    manualOpen[fundName] = true;
    manualModes[fundName] = "code";
    manualInputs[fundName] =
      current?.manual && !current.portfolio ? current.code : "";
  }

  /** 打开「记为投顾组合」态：预填默认自建码（LCT- 名称缩略），可改 */
  function openPortfolioManual(fundName: string) {
    const current = matchedMap[fundName];
    manualOpen[fundName] = true;
    manualModes[fundName] = "portfolio";
    manualInputs[fundName] =
      current?.manual && current.portfolio
        ? current.code
        : defaultPortfolioCode(fundName);
  }

  /**
   * 收起手填态。
   *
   * 首次补码时回到搜索态；换码中途放弃则回到「已匹配」——旧码一直留在行上，
   * 此时若也退回搜索态，用户会以为刚才那次匹配被清掉了。
   */
  function closeManual(fundName: string) {
    delete manualOpen[fundName];
    delete manualInputs[fundName];
    delete manualModes[fundName];
    if (matchedMap[fundName]) delete rebinding[fundName];
  }

  function setManualInput(fundName: string, value: string) {
    manualInputs[fundName] = value;
  }

  // 撤回匹配 = 回到补码之前
  function clearMatch(fundName: string) {
    const snapshots = origins[fundName];
    if (snapshots?.length) {
      // 按 `_rowKey` 还原 symbol 与 type：原本是 `UNKNOWN` 的仍回 `UNKNOWN`，
      // 原本是银行理财的仍回 bank_wealth。清成空串 ≠ 回到原样。
      const rows = opts
        .previewData()
        .filter(row => (row.name ?? "").trim() === fundName);
      restoreCodeBinding(rows, snapshots);
    } else {
      // 兜底（快照丢失）：只撤本抽屉写进去的那个码，同名行原有的码不碰
      const assigned = matchedMap[fundName]?.code;
      const clearedRows = opts
        .previewData()
        .filter(
          row => row.name === fundName && assigned && row.symbol === assigned
        );
      setRowsCode(clearedRows, "");
      setRowsProductType(clearedRows, "fund");
    }
    delete matchedMap[fundName];
    delete origins[fundName];
    delete rebinding[fundName];
    delete manualOpen[fundName];
    delete manualInputs[fundName];
    delete manualModes[fundName];
    // 回到可搜索态：把关键字复位成产品名，并清掉上一次的候选与「搜过」标
    searchInputs[fundName] = fundName;
    delete searchResults[fundName];
    searchedNames[fundName] = false;
    ElMessage.info(`已撤回「${fundName}」的匹配`);
    notifyChangedSoon();
  }

  /**
   * 打开抽屉时同步列表（#3625）。
   *
   * 三件事，缺一件就会重现「改不回来」：
   * 1. **不清空 `matchedMap`**——抽屉实例是常驻的，关掉再开必须还能看到上次匹配了什么；
   * 2. 新出现的缺码产品补进列表，已消失的产品剔除；
   * 3. 校验每个「已匹配」记录仍然成立（行上确实还是那个码），否则丢弃——
   *    换了一份文件后 `_rowKey` 会重排，留着旧状态会让撤回写到别的行上。
   */
  function syncItems() {
    for (const item of opts.missingFundNames()) {
      const local = items.value.find(i => i.name === item.name);
      if (local) {
        // 只更新还没匹配的计数：匹配后缺码行数为 0，卡片要显示「已应用 N 条」
        if (!matchedMap[item.name]) local.count = item.count;
      } else {
        items.value.push({ name: item.name, count: item.count });
      }
    }

    const namesInPreview = new Set(
      opts.previewData().map(row => (row.name ?? "").trim())
    );
    items.value = items.value.filter(i => namesInPreview.has(i.name));

    // 行上已不是这个码 ⇒ 这份匹配记录对不上当前数据了（换文件 / 撤回后重开）
    for (const name of Object.keys(matchedMap)) {
      const code = matchedMap[name]?.code;
      const stillBound =
        !code ||
        opts
          .previewData()
          .some(row => (row.name ?? "").trim() === name && row.symbol === code);
      if (!stillBound) {
        delete matchedMap[name];
        delete origins[name];
        delete rebinding[name];
        delete manualOpen[name];
        delete manualInputs[name];
        delete manualModes[name];
      }
    }

    // 预填搜索框：只给还没匹配、且没填过关键字的
    items.value.forEach(i => {
      if (!matchedMap[i.name] && !searchInputs[i.name]) {
        searchInputs[i.name] = i.name;
      }
    });
  }

  watch(opts.isOpen, val => {
    if (val) syncItems();
  });

  return {
    items,
    allMatched,
    unmatchedCount,
    cardViews,
    searchFund,
    applyMatch,
    confirmManual,
    startRebind,
    openManual,
    openPortfolioManual,
    closeManual,
    setManualInput,
    clearMatch
  };
}
