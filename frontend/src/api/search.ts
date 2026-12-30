import { http } from "@/utils/http";

/** 品种差异化展示字段（#1285 消费），按 asset_type 可选出现 */
export interface AssetSearchExtra {
  platform?: string | null;
  risk_level?: string | null;
  host?: string | null;
  company?: string | null;
  exchange?: string | null;
  /** 指数编制/发布机构（#1425，如「中证指数公司」「国证指数」）。
   *  后端按 source + 交易所/代码段派生，判定不出不下发该字段 → 前端不展示（宁缺勿错）。 */
  publisher?: string | null;
  /** 银行理财的存续状态（#3407，实测值如「运行期」「已到期」）。
   *  只用于让用户分辨「这只还能不能买」，**不参与任何计算**：已到期的产品照样要能搜到
   *  （补记历史时它正是用户要找的那只），所以后端只排序不丢弃。
   *  注意：目录候选来自宽表，宽表没有这个字段 ⇒ 未补详情时为空串，用 term_type 兜底。 */
  status?: string | null;
  /** 银行理财的产品登记编码（#3407 二期）：产品级、A/B/C 份额共享。
   *  身份键 `code` 是份额级的金牛代码，登记编码只作核对与检索（用户说明书上印的是它）。 */
  reg_code?: string | null;
  /** 银行理财的发行机构（如「招银理财有限责任公司」） */
  issuer?: string | null;
  /** 银行理财的投资类型一级（「固定收益类」「现金管理类」…） */
  invest_type?: string | null;
  /** 银行理财的期限类型（「日开放」「6-12个月(含)」…）：宽表有、详情才有到期日 */
  term_type?: string | null;
  /** 到期日（ISO 日期）。宽表没有该字段，**只有补过详情才有值** ⇒ 缺值不等于无到期日 */
  maturity_date?: string | null;
  /** 该产品详情是否已补全（后端 detail_fetched_at 非空）。
   *  前端据此决定「距到期 N 天」能不能显示，避免把「没补过」画成「无到期日」。 */
  detail_ready?: boolean;
  /** #3643 后续 补码记忆层：候选来自持久别名表（系统按上次确认过的映射自动补上），
   *  前端画「曾自动匹配」成功态 chip——表明这是自动匹配结果而非用户输入。 */
  alias?: boolean;
  /**
   * 补码**猜测**候选（`POST /api/importers/guess-codes/` 下发，与 `alias` 不是一回事）：
   * `alias` 是「这个名字以前确认过」，本字段是「按名称相似度推测可能是这只」。
   *
   * - `suggest` = 榜首且与次优拉开差距，值得提示为「建议」，但仍需用户点选；
   * - `candidate` = 仅候选（A/C 并列等），只作为普通选项列出。
   *
   * **绝不自动落库**：两种取值都只是展示层标记（owner 2026-12-18 裁定）。
   */
  guess?: "suggest" | "candidate";
}

/** 聚合搜索统一信封条目（#1286）：code 即 watchlist.symbol 的取值
 * （场内 SH600519 形态 / 场外基金 6 位码 / 经理 MGR_ 前缀 / 组合平台原生码）；
 * market/venue 为空串表示无市场实体（经理/组合） */
export interface AssetSearchResult {
  code: string;
  name: string;
  asset_type: string;
  market: string;
  venue: string;
  extra?: AssetSearchExtra;
}

/** 指数源每页条数（#3817）：与后端 `services/index/index_search.py::INDEX_PROVIDER_LIMIT`
 *  必须一致——「加载更多」靠它判断「这一页是不是满的、后面还有没有」。
 *  后端改这个值时这里要同步改（改完 `pnpm test:unit` 的 assetSearchPaging.spec 会红）。 */
export const INDEX_PAGE_SIZE = 30;

/** 统一资产聚合搜索（证券/基金/指数/投顾组合/基金经理一次扇出）。
 *
 * `page`（#3817）：只对**指数源**分页（名录 4.2k 条、每页 30 条）；其它品种本就
 * 各自封顶 10 条、忽略该参数。不传 / 1 = 第 1 页。 */
export function searchAssets(keyword: string, page?: number) {
  const params: Record<string, string | number> = { q: keyword };
  if (page && page > 1) params.page = page;
  return http.request<{
    data: AssetSearchResult[];
    message: string;
    error_code: number | string;
  }>("get", "/api/search/assets/", { params });
}
