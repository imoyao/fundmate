import { ref } from "vue";
import { ElMessage } from "element-plus";
import { searchSecurities } from "@/api/securities";
import { searchFunds } from "@/api/funds";
import type { FundSearchItem } from "@/api/funds";
import { searchAssets } from "@/api/search";
import { getAdvisorPlatformLabel } from "@/constants/advisorPlatform";
import { DEFAULT_SUB_RATE } from "@/utils/trading";

/** 证券/基金搜索结果项（原 BuyForm.vue 局部 interface，#980 拆出供子组件共用） */
export interface SecurityOption {
  symbol: string;
  name: string;
  market: string;
  type: string;
  type_label?: string;
  subscription_rate?: number;
  is_money_fund?: boolean;
  code?: string;
  is_manual?: boolean;
  /** 场内 LOF/ETF 被「场外申购」开关改写后的场外形（BuyVenueToggle 置位） */
  otc?: boolean;
}

/**
 * 识别货币基金：以后端字段为准，代码段只作旧后端的降级兜底（#1661 收紧）。
 * 1. `/api/funds/search/` 的 is_money_fund 是**三态**（true / false / null，见
 *    `FundService._judge_money_fund`）：true → 货基；false / null → 非货基。
 *    null 表示名录里没有类型信息，此时**不猜**（宁漏不误）。
 * 2. 字段完全缺失（旧后端）时才回退代码段，且**必须先有交易所前缀**，与后端
 *    `fund_utils._code_segment_fallback` 同口径：SZ + 1[01]xxxx（深市货币基金/现金管理）、
 *    SH + 97xxxx（沪市现金管理产品）。
 *
 * 为什么不再用裸 `/^1[01]\d{4}$/`：场外基金代码由证监会独立分配，与交易所代码段无关
 * ——100016 富国天源沪港深平衡混合、110001 易方达平稳增长混合 都落在该段内；实测后端
 * `funds` 名录中命中该段的 106 个代码里 **0 个**是货币型。误判为货基会让后端价格任务
 * 按面值 1.0000 回写 current_price（持仓市值塌成「份额数」），故一律偏向漏判；即便前端
 * 这里判成 fund，后端写入路径仍会按 market 名录重新判定货基，不会漏掉真货基。
 *
 * 命中后前端提交 type='money_fund'。后端 #1233 改造后：
 * - 手动记账（本表单）走 POST /api/positions/ → process_buy_or_deposit(force_create_position=True)，
 *   照常建持仓、流水关联持仓；
 * - 交易导入路径仍只记孤儿资金流水（position_id=None、entry_status='orphan'）。
 */
export function resolveFundAssetType(
  code: string,
  isMoneyFund?: boolean | null
): "money_fund" | "fund" {
  if (isMoneyFund === true) return "money_fund";
  if (isMoneyFund === false) return "fund";
  return /^(?:SZ1[01]\d{4}|SH97\d{4})$/.test(code.trim().toUpperCase())
    ? "money_fund"
    : "fund";
}

/** 手填输入是否像「有代码的品种」：6 位数字，可带交易所前缀 */
function looksLikeCode(q: string): boolean {
  return /^(?:SH|SZ|BJ)?\d{6}$/i.test(q.trim());
}

/** 搜不到结果 / 搜索服务挂掉时的兜底项：允许用户按代码或名称手填 */
function buildManualOption(query: string, ledgerType: string): SecurityOption {
  const q = query.trim();
  // bank 账户里「不像代码」的输入按银行理财处理（#931 / D121）：用户手边有的是
  // 产品名与登记编码（字母+数字，如 Z7001234ABCD），而原来一律推成 fund，
  // 记进去就成了「一只场外基金」——品类错，收益分层也跟着错。
  // 仍像代码的输入保留基金口径：银行渠道代销的场外基金要照常能记。
  if (ledgerType === "bank" && !looksLikeCode(q)) {
    return {
      // symbol 落登记编码（D121 的身份键）；空 market 对应 NO_VENUE，不能填 CN_A
      symbol: q.toUpperCase(),
      name: q,
      market: "",
      type: "bank_wealth",
      type_label: "银行理财（手填）",
      is_manual: true
    };
  }
  const isFundLedger = ledgerType === "fund" || ledgerType === "bank";
  const manualType = isFundLedger
    ? resolveFundAssetType(query.trim())
    : "stock";
  return {
    symbol: query.trim().toUpperCase(),
    name: query.trim(),
    market: "CN_A",
    type: manualType,
    type_label: manualType === "money_fund" ? "货币基金" : "手动输入",
    is_manual: true
  };
}

/**
 * 投顾组合并入买入候选（D70 / #2740）。
 *
 * 组合是**可记账**的实体（进 positions、强制 balance 模式），所以它必须能在买入表单被搜到
 * ——否则「支持记账投顾组合」只是个后端能力。但它没有份额与净值，品类与基金完全不同，
 * 故只并 `portfolio`：`manager` / `index` 仍不进 positions（D70），不进买入候选。
 *
 * 走聚合搜索 `/api/search/assets/`（`useAssetSearch` 的注释里早已写明其用途包含
 * 「组合购买记账录入」），**不是** `/api/funds/search/`——后者只查 funds 名录，永远搜不到组合
 * （`services/asset/asset_search._search_advisor_portfolios` 才是组合的 Provider）。
 *
 * ## 银行理财为什么也在这里并（#931 一期的缺口）
 *
 * 一期把 `search_bank_wealth` 注册进了聚合搜索的 Provider 表，但前端这里只 `filter`
 * `portfolio` —— 后端的理财候选**从未到达过候选列表**。结果是：用户录过一次「招银理财
 * 朝朝宝」，第二次记账仍要重新手敲登记编码与名称，一期做的搜索源等于白做。
 *
 * 只在 `bank` 账户下并：理财在银行渠道销售，基金/股票账户记它是品类错
 * （与 `buildManualOption` 的「bank 账户才推 bank_wealth」同一口径）。
 */
async function fetchAggregateOptions(
  query: string,
  ledgerType: string
): Promise<SecurityOption[]> {
  // 允许并入的品类：组合对所有账户开放，银行理财仅 bank 账户
  const allowed = new Set<string>(["portfolio"]);
  if (ledgerType === "bank") allowed.add("bank_wealth");
  try {
    const res = await searchAssets(query);
    return (res?.data ?? [])
      .filter(d => allowed.has(d.asset_type))
      .map(d => {
        if (d.asset_type === "bank_wealth") {
          // 状态（补过详情才有）优先，其次期限类型 —— 目录候选来自宽表，没有产品状态，
          // 但「日开放 / 6-12个月」同样能把同名产品区分开（#3407 二期：候选改走本地目录）
          const extra = d.extra ?? {};
          const primary = extra.status || extra.term_type;
          const bits = [primary, extra.risk_level].filter(Boolean);
          return {
            symbol: d.code,
            name: d.name,
            // 理财无市场/场所归属（后端 venue 推断为 NO_VENUE），空串原样保留
            market: d.market ?? "",
            type: "bank_wealth",
            type_label: bits.length
              ? `银行理财 · ${bits.join(" · ")}`
              : "银行理财"
          };
        }
        const platform = getAdvisorPlatformLabel(d.extra?.platform);
        return {
          symbol: d.code,
          name: d.name,
          // 组合无市场/场所归属（后端 market/venue 均为空串，venue 推断为 NO_VENUE）
          market: d.market ?? "",
          type: "portfolio",
          type_label: platform ? `投顾组合 · ${platform}` : "投顾组合"
        };
      });
  } catch {
    // 聚合搜索失败不让整条搜索链路失败：组合/理财候选缺席，用户仍能正常记基金/证券
    return [];
  }
}

/**
 * 远程搜索：按账户类型分流到基金 / 证券接口，空结果降级为手填项。
 * @param getLedgerType 当前账户类型（调用时读取，账户切换后立即生效）
 */
export function useSecuritySearch(getLedgerType: () => string) {
  const searchLoading = ref(false);
  const securityOptions = ref<SecurityOption[]>([]);

  async function remoteSearch(query: string) {
    if (!query) {
      securityOptions.value = [];
      return;
    }
    searchLoading.value = true;
    const type = getLedgerType();
    try {
      let opts: SecurityOption[] = [];
      if (type === "fund" || type === "bank") {
        const res = await searchFunds(query);
        const arr = Array.isArray(res) ? res : (res.data ?? []);
        opts = arr.map((f: FundSearchItem) => {
          const assetType = resolveFundAssetType(f.code, f.is_money_fund);
          return {
            symbol: f.code,
            name: f.name,
            market: "CN_A",
            type: assetType,
            type_label: assetType === "money_fund" ? "货币基金" : "基金",
            subscription_rate: f.subscription_rate || DEFAULT_SUB_RATE
          };
        });
        // 投顾组合与银行理财只在基金/银行账户下可买（股票账户不陈列）
        opts = [...opts, ...(await fetchAggregateOptions(query, type))];
      } else {
        const res = await searchSecurities(query);
        const arr = Array.isArray(res) ? res : (res?.data ?? []);
        const typeLabels: Record<string, string> = {
          stock: "股票",
          bond: "可转债",
          etf: "ETF"
        };
        opts = arr.map((s: SecurityOption) => ({
          symbol: s.symbol,
          name: s.name,
          market: s.market,
          type: s.type,
          type_label: typeLabels[s.type] || s.type
        }));
      }
      if (opts.length === 0 && query.trim()) {
        opts = [buildManualOption(query, type)];
      }
      securityOptions.value = opts;
    } catch {
      if (query.trim()) {
        securityOptions.value = [buildManualOption(query, getLedgerType())];
      }
      ElMessage.warning("搜索服务暂不可用，已提供手动输入选项");
    } finally {
      searchLoading.value = false;
    }
  }

  /** 账户类型切换：旧选项是上一个账户的品类，必须清掉 */
  function reset() {
    securityOptions.value = [];
  }

  return { searchLoading, securityOptions, remoteSearch, reset };
}
