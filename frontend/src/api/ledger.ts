import { http } from "@/utils/http";
import type { ApiResponse, DeleteResponse, Position } from "@/api/types";
import type { DividendMode } from "@/constants";

export interface LedgerItem {
  id: number;
  name: string;
  ledger_type: string;
  currency: string;
  notes: string;
  default_allocation?: string;
  linked_cash_ledger_id?: number | null; // 新增
  /** 类现金产品绑定（#1137）：绑定的基金 id（「余额宝」概念，null=未绑定） */
  linked_money_fund_id?: number | null;
  /** 绑定类现金产品的基金代码（出参回显用，入参也用 code） */
  linked_money_fund_code?: string | null;
  /** 绑定类现金产品的名称（出参回显用） */
  linked_money_fund_name?: string | null;
  /** 卖出/赎回回款是否自动申购绑定的类现金产品（默认 false，需先绑定） */
  auto_purchase_money_fund?: boolean;
  /** 关联投资组合 id（账户详情页编辑弹窗使用） */
  portfolio_id?: number | null;
  /** 费率配置（证券/基金账户编辑弹窗使用） */
  fee_config?: Record<string, unknown> | null;
  /** 创建时间（ISO 字符串），用于下拉内部稳定排序 */
  created_at?: string | null;
  /** 最近使用时间：账户最后一笔交易的确认日期（ISO 字符串），用于"最近使用优先"排序 */
  last_used_at?: string | null;
  /** 关联基金销售机构 id（AMAC 名录，可选关联；null/缺省=不关联） */
  sales_institution_id?: number | null;
  /** 是否活跃：false=已归档（保留数据、仍参与收益计算，仅默认隐藏于列表） */
  is_active?: boolean;
  /** 组内手动排序序号；null=按持仓金额降序默认排序（#1083） */
  display_order?: number | null;
  /** 渠道分组（用户可见分组，后端返回；列表按此分组，后端据其派生 ledger_type） */
  channel_category?: string | null;
  /** 归属家庭成员 ID（#1173，null=未归属/家庭共有） */
  owner_member_id?: number | null;
  /** 归属家庭成员称谓（#1173，出参回显用） */
  owner_member_name?: string | null;
}

/**
 * 账户的上游绑定（账户卡片「上游同步」角标）。
 *
 * 与「连接器支持账户同步」不是一回事：后者是所有使用者的能力声明（8 家里只有
 * 同花顺投资账本 / 天天基金为真），本类型描述的是**这一本账**绑了哪个上游账户——
 * 没有绑定就是 `null`，卡片不渲染角标。只下发当前用户自己的绑定。
 */
export interface LedgerSyncLink {
  /** 上游服务 provider 名（`ttfund` / `tzzb`） */
  provider: string;
  /** 上游服务中文名（后端下发，前端不维护映射） */
  provider_name: string;
  /** 上游账户组键（`connector` / `fund_key` 等原文） */
  group: string;
  /** 组的中文名（如「连接器账户」） */
  group_label: string;
  upstream_account_id: string;
  /** 最近一次成功同步的时刻（ISO）；`null` = 绑定过但还没同步过 */
  last_synced_at: string | null;
}

/**
 * 账户**列表项**：账面字段 + 后端按 `ledger_type` 现算的摘要统计。
 *
 * 摘要字段全部可选，因为它们是 `LedgerService.attach_ledger_summary` 按类型**择一**
 * 覆写的（`total_market_value` / `pnl` / `position_count` 是公共三项；`cash_balance`
 * 仅 stock/bank/property；`linked_liability` / `money_fund_*` 仅 bank；
 * `asset_count` 仅 property）。声明成「都有且必填」等于把「该类型没有这个口径」
 * 谎报成「一定是 0」，页面会照常渲染一张 0 元卡。
 */
export interface LedgerListItem extends LedgerItem {
  /** 该账户持仓 / 资产总市值（元） */
  total_market_value?: number;
  /** 持仓浮动盈亏（元） */
  pnl?: number;
  /** 持仓数量（property 类型下为资产条数） */
  position_count?: number;
  /** 现金余额（元）：仅 stock / bank / property 有口径 */
  cash_balance?: number;
  /** 实物资产条数：仅 property 有口径 */
  asset_count?: number;
  /** 关联负债（元）：仅 bank 有口径 */
  linked_liability?: number;
  /** 账户内货基市值（元）：仅 bank 有口径 */
  money_fund_amount?: number;
  /** 货基占账户总资产比例（0~1）：仅 bank 有口径 */
  money_fund_ratio?: number;
  /**
   * 累计盈亏三段（2026-11-10）：`total = 已实现 + 持仓浮盈 − 买入费`。
   *
   * **仅 stock / fund / e_account 下发**，bank / property 没有这套口径（bank 的成本基数
   * 取流水净投入，与卡片上的「市值 − 成本」不是一回事）。故三者都是可选的：
   * 缺失代表「该账户没有这个口径」，页面必须**整项不渲染**，不能 `?? 0` 画成 0 元
   * ——那会被读成「不赚不亏」。
   */
  realized_pnl?: number;
  /** 买入侧手续费（元，正数）：卖出费已在 `realized_pnl` 里扣过，不重复计 */
  buy_fee?: number;
  /** 累计盈亏（元）= `pnl + realized_pnl − buy_fee`，与卡片上两个数字逐分可加 */
  total_pnl?: number;
  /**
   * 上游绑定（2026-12-21）：本账绑定的上游账户与其最近同步时刻；`null` = 没绑过。
   * 卡片据此渲染「上游同步」角标——**不要**用连接器目录的 `supports_sync` 冒充它。
   */
  sync_link?: LedgerSyncLink | null;
}

/**
 * 账户资金全景的**分组**（`GET /api/ledgers/overview/`）：
 * 按 `ledger_type` 聚合的一组，`count` 是**来源组数**而非账户个数
 * （`deleted` 组见 `LedgerService.get_overview_stats` 的注释）。
 */
export interface LedgerOverviewGroup {
  type: string;
  label: string;
  count: number;
  total: number;
}

/** 账户资金全景（`GET /api/ledgers/overview/`） */
export interface LedgerOverviewData {
  groups: LedgerOverviewGroup[];
  /** 负债总额（元，正数） */
  liability_total: number;
  /** 净资产（元）= 各组 total 之和 − 负债总额，由后端算好，前端不得现算 */
  net_worth: number;
}

/**
 * 基金销售机构（AMAC 权威名录，账户可选关联）。
 * is_common/common_sort/display_name 由后端 AMAC job 幂等策展（#1081）；
 * org_type 为 AMAC 原始 11 类，前端映射为展示标签组（独立/银行/券商/保险/其他）。
 * 字段均可选以兼容后端未部署新字段时的旧响应。
 */
export interface SalesInstitution {
  id: number;
  org_name: string;
  display_name?: string | null;
  /** AMAC 原始机构类型（11 类），如「证券公司」「独立基金销售机构」 */
  org_type?: string | null;
  /** 常用机构标志（中基协保有规模 Top10 + 5 大互联网平台 = 15 家） */
  is_common?: boolean;
  /** 常用组内排序（小者在前），非常用为 null/缺省 */
  common_sort?: number | null;
  /** 名称拼音首字母简拼（后端 AMAC job 派生），供下拉检索（如 ht=华泰证券） */
  pinyin_short?: string | null;
  /** 名称+别名拼音全拼（空格分隔，后端派生 #2980），供全拼检索（如 zhifubao=支付宝） */
  pinyin_full?: string | null;
}

/**
 * 获取启用中的基金销售机构名录（GET /api/ledgers/sales-institutions/）。
 *
 * @param params 可选过滤参数；params.org_types 为逗号分隔（或重复传参）的原始 org_type 过滤（后端契约 #1082），缺省返回全部。
 */
export function getSalesInstitutions(params?: { org_types?: string }) {
  return http.request<{ data: SalesInstitution[] }>(
    "get",
    "/api/ledgers/sales-institutions/",
    { params }
  );
}

/** 获取用户的所有账户列表。includeArchived=true 时一并取回已归档账户。 */
export function getLedgers(includeArchived: boolean = false) {
  return http.request<ApiResponse<LedgerListItem[]>>("get", "/api/ledgers/", {
    params: { include_archived: includeArchived }
  });
}

/** 归档账户：保留全部数据、仅从日常视图隐藏（POST /api/ledgers/<id>/archive/） */
export function archiveLedger(id: number) {
  return http.request("post", `/api/ledgers/${id}/archive/`);
}

/** 激活账户：重新出现在日常视图（POST /api/ledgers/<id>/unarchive/） */
export function unarchiveLedger(id: number) {
  return http.request("post", `/api/ledgers/${id}/unarchive/`);
}

/** 创建新的账户 */
export function createLedger(data: {
  name: string;
  ledger_type?: string;
  /** 渠道分组：后端据其派生 ledger_type（创建时优先传 channel_category） */
  channel_category?: string;
  notes?: string;
  default_allocation?: string;
  currency?: string;
  linked_cash_ledger_id?: number | null;
  portfolio_id?: number | null;
  fee_config?: Record<string, unknown> | null;
  sales_institution_id?: number | null;
  /** 类现金产品：基金代码（#1137，后端据其解析 funds.id 存储） */
  linked_money_fund_code?: string | null;
  /** 卖出/赎回回款是否自动申购该类现金产品（需先绑定，否则后端 400） */
  auto_purchase_money_fund?: boolean;
  /** 归属家庭成员 ID（#1173，null=未归属/家庭共有） */
  owner_member_id?: number | null;
}) {
  return http.request<ApiResponse<LedgerItem>>("post", "/api/ledgers/", {
    data
  });
}

export function updateLedger(
  id: number,
  data: {
    name?: string;
    /** 渠道分组（用户可见分组，编辑账户时下发，避免误写 ledger_type 触发类型不可更改）。
     *  注意：ledger_type（计算口径键）不可变，编辑接口不接受该字段，下发会被后端忽略/拒绝。 */
    channel_category?: string;
    default_allocation?: string | null;
    notes?: string;
    linked_cash_ledger_id?: number | null;
    portfolio_id?: number | null;
    fee_config?: Record<string, unknown> | null;
    sales_institution_id?: number | null;
    /** 类现金产品：基金代码（#1137，null 表示解绑，解绑后开关自动关闭） */
    linked_money_fund_code?: string | null;
    /** 卖出/赎回回款是否自动申购该类现金产品（需先绑定，否则后端 400） */
    auto_purchase_money_fund?: boolean;
    /** 归属家庭成员 ID（#1173，null=解绑 → 回到「未归属/家庭共有」） */
    owner_member_id?: number | null;
  }
) {
  return http.request("patch", `/api/ledgers/${id}/`, { data });
}

export function deleteLedger(id: number) {
  return http.request("delete", `/api/ledgers/${id}/`);
}

/** 组内手动排序落库（#1083）：发送该类型下的完整有序 id 列表 */
export function reorderLedgers(ledgerType: string, orderedIds: number[]) {
  return http.request("patch", "/api/ledgers/reorder/", {
    data: { ledger_type: ledgerType, ordered_ids: orderedIds }
  });
}

export function getLedgersOverview() {
  return http.request<ApiResponse<LedgerOverviewData>>(
    "get",
    "/api/ledgers/overview/"
  );
}

/** 删除账户，可选择同时删除持仓 */
export function deleteLedgerWithOptions(
  id: number,
  deletePositions: boolean = false
) {
  return http.request<DeleteResponse>("delete", `/api/ledgers/${id}/`, {
    params: { delete_positions: deletePositions }
  });
}

// ── 账本批量迁移（两段式，docs/design/ledger-merge-design.md §4）──
// preview 只读不写库（回滚 = 不提交），commit 单事务整体提交。

/** 迁移行类型：position=可交易持仓，asset=静态资产 */
export type MigrationItemKind = "position" | "asset";

/** 迁移分类：keep=直接迁移；duplicate=精确重复自动丢弃；conflict=需用户决议 */
export type MigrationClassification = "keep" | "duplicate" | "conflict";

/** 系统建议（仅 conflict 行可能非 null；merge 仅持仓行有意义） */
export type MigrationSuggestion = "keep_target" | "merge" | null;

/** 用户决议动作：持仓三选（含 merge），资产仅前两者 */
export type MigrationAction = "keep_source" | "keep_target" | "merge";

/** 持仓快照（可读值：份额为份、成本价为元） */
export interface MigrationPositionSnapshot {
  quantity: number;
  avg_price: number;
  confirm_date: string | null;
}

/** 资产快照（可读值：元） */
export interface MigrationAssetSnapshot {
  amount: number;
}

interface MigrationPreviewItemBase {
  /** 标的代码；资产行为 null */
  symbol: string | null;
  name: string;
  classification: MigrationClassification;
  suggestion: MigrationSuggestion;
  /** 不一致字段名列表（仅 conflict 行非空），如 ["quantity", "avg_price"] */
  conflict_fields: string[];
}

/** 预览明细行：持仓按 symbol 定位，数值为份额/成本价/成本日 */
export interface MigrationPositionPreviewItem extends MigrationPreviewItemBase {
  kind: "position";
  /**
   * 资产类型（如 fund/stock），前端据此切换字段术语：
   * fund 走「确认份额/确认净值/确认日期」口径，其余走「持仓数量/成本价/成本日期」。
   * 可选以兼容后端灰度期缺省，缺省按非基金处理。
   */
  asset_type?: string;
  source: MigrationPositionSnapshot;
  target: MigrationPositionSnapshot | null;
}

/**
 * 预览明细行：资产按 name+major_category+minor_category 定位。
 * major/minor_category 为 commit 决议回传所需（契约正文未列出但提交必需，
 * 后端在资产行补充输出；缺省时前端兜底空串，仅影响资产冲突决议的定位）。
 */
export interface MigrationAssetPreviewItem extends MigrationPreviewItemBase {
  kind: "asset";
  major_category?: string;
  minor_category?: string;
  source: MigrationAssetSnapshot;
  target: MigrationAssetSnapshot | null;
}

export type MigrationPreviewItem =
  MigrationPositionPreviewItem | MigrationAssetPreviewItem;

/** 守恒校验结果（迁移前后数量核对；字段随实现扩展，均为可读值） */
export interface MigrationConservation {
  source_out_positions?: number;
  target_in_positions?: number;
  source_out_assets?: number;
  target_in_assets?: number;
}

/** 账本绑定的销售机构（null=该侧未绑定机构） */
export interface MigrationInstitutionRef {
  id: number;
  name: string;
}

/** 双方销售机构绑定情况：cross_institution=true 表示双方绑定了不同机构 */
export interface MigrationInstitutionInfo {
  source: MigrationInstitutionRef | null;
  target: MigrationInstitutionRef | null;
  cross_institution: boolean;
}

/** 预览响应 data（institution 可选以兼容后端未部署新字段时的旧响应） */
export interface MigrationPreviewResult {
  items: MigrationPreviewItem[];
  conservation?: MigrationConservation;
  institution?: MigrationInstitutionInfo;
}

/** 提交决议项：持仓按 symbol 三选一；资产按三级分类键二选一（无合并语义） */
export type MigrationResolution =
  | {
      kind: "position";
      symbol: string;
      action: MigrationAction;
    }
  | {
      kind: "asset";
      name: string;
      major_category: string;
      minor_category: string;
      action: Exclude<MigrationAction, "merge">;
    };

/** 提交入参（allow_cross_institution 仅跨机构迁移且用户二次确认后携带） */
export interface MigrationCommitPayload {
  target_ledger_id: number;
  resolutions: MigrationResolution[];
  allow_cross_institution?: boolean;
}

/** 提交响应 data（各项计数与守恒结果；字段缺省时前端降级用本地预览计数展示） */
export interface MigrationCommitResult {
  position_count?: number;
  asset_count?: number;
  total?: number;
  conservation?: MigrationConservation;
}

/** 迁移预览（只读）：POST /api/ledgers/<id>/migrations/preview/ */
export function previewLedgerMigration(
  sourceLedgerId: number,
  targetLedgerId: number
) {
  return http.request<ApiResponse<MigrationPreviewResult>>(
    "post",
    `/api/ledgers/${sourceLedgerId}/migrations/preview/`,
    { data: { target_ledger_id: targetLedgerId } }
  );
}

/** 迁移提交（单事务，失败整体回滚、源数据原样）：POST /api/ledgers/<id>/migrations/commit/ */
export function commitLedgerMigration(
  sourceLedgerId: number,
  payload: MigrationCommitPayload
) {
  return http.request<ApiResponse<MigrationCommitResult>>(
    "post",
    `/api/ledgers/${sourceLedgerId}/migrations/commit/`,
    { data: payload }
  );
}

/** 未归置持仓归入结果 */
export interface OrphanMigrationResult {
  position_count: number;
  asset_count: number;
  transaction_count: number;
  total: number;
}

/** 未归置持仓清理结果 */
export interface OrphanCleanupResult {
  position_count: number;
  asset_count: number;
  transaction_count: number;
}

/** 将全部未归置持仓归入指定账户 */
export function migrateOrphanPositions(targetLedgerId: number) {
  return http.request<{ data: OrphanMigrationResult }>(
    "post",
    "/api/ledgers/orphan/migrations/",
    {
      data: { target_ledger_id: targetLedgerId }
    }
  );
}

/** 清理全部未归置持仓（级联删除关联交易） */
export function deleteOrphanPositions() {
  return http.request<{ data: OrphanCleanupResult }>(
    "delete",
    "/api/ledgers/orphan/"
  );
}

/** 未归置持仓明细项 */
export interface OrphanPositionItem {
  id: number;
  symbol: string;
  name: string | null;
  quantity: number;
  avg_price: number;
  market_value: number;
  pnl: number;
}

/** 未归置资产明细项 */
export interface OrphanAssetItem {
  id: number;
  name: string;
  amount: number;
  major_category: string;
}

/** 未归置交易明细项 */
export interface OrphanTransactionItem {
  id: number;
  position_name: string;
  txn_type: string;
  amount: number;
  /** 交易日（`YYYY-MM-DD`）：展示口径交易日优先、确认日兜底（#2712） */
  trade_date: string | null;
  confirm_date: string | null;
}

/** 未归置明细汇总 */
export interface OrphanDetailSummary {
  position_count: number;
  asset_count: number;
  transaction_count: number;
  total_market_value: number;
}

/** 未归置明细响应（GET /api/ledgers/orphan/detail/） */
export interface OrphanDetailResponse {
  positions: OrphanPositionItem[];
  assets: OrphanAssetItem[];
  transactions: OrphanTransactionItem[];
  summary: OrphanDetailSummary;
}

/** 未归置数据明细（孤儿持仓/资产/交易清单 + 汇总） */
export function getOrphanDetail() {
  return http.request<{ data: OrphanDetailResponse }>(
    "get",
    "/api/ledgers/orphan/detail/"
  );
}

// ── 账户详情页专用 ──

/** 持仓编辑入参：后端 PATCH /api/ledgers/<lid>/positions/<pid>/ 仅接受这几个字段，
 *  其余字段会被静默丢弃（迁移持仓归属请改调 PATCH /api/positions/<id>/ 传 ledger_id） */
export interface LedgerPositionUpdateInput {
  /** 配置目标（原样存储，不做解析） */
  allocation?: string | null;
  /** 现价（元），后端经 Money.yuan_to_price_units 换算入库 */
  current_price?: number;
  notes?: string | null;
  /** 到期日 `YYYY-MM-DD`（#931）：仅逆回购 / 银行理财可设，其余品类后端 400；
   *  `null` = 清空。清空逆回购的到期日等于「视为未到期、一直计入投资」 */
  maturity_date?: string | null;
  /** 产品名称（#931）：**仅银行理财**可改，其余品类后端 400——它们的名称是行情
   *  名录的投影，改它只会让持仓与名录对不上。空串 = 清空（展示回落显示编码） */
  name?: string | null;
  /** 登记编码（#931）：仅银行理财可改；后端归一成大写去空白，且会连同该持仓的
   *  流水快照一起改（`symbol` 是持仓身份与流水匹配键，不是装饰文本） */
  symbol?: string;
  /** 人工更新市值（元，#3407）：仅 balance 估值品类（银行理财/投顾组合）可改，
   *  后端换算为分并刷新 value_override_at */
  market_value_override?: number | null;
}

/** 交易编辑入参（PATCH /api/ledgers/<lid>/transactions/<tid>/，#1112）。
 *  归属类字段（ledger_id/symbol/account 等）后端直接 400 拒绝，禁止出现在此类型。
 *  金额/价格字段均为元，quantity 为份，日期为 YYYY-MM-DD；quantity/price 变更
 *  且未显式给 amount 时，后端按 价格×数量 重算毛额。 */
export interface LedgerTransactionUpdateInput {
  quantity?: number;
  price?: number;
  fee?: number;
  amount?: number;
  /** 后端对 None 安全跳过（不更新该字段） */
  trade_date?: string | null;
  confirm_date?: string | null;
  notes?: string | null;
  /** 分红方式（仅 `txn_type='dividend'`）：显式切换或保持在再投时传 */
  dividend_mode?: DividendMode;
  /** 再投净值（元），`dividend_mode='reinvest'` 时必填 */
  reinvest_nav?: number;
  /** 再投份额（份），`dividend_mode='reinvest'` 时必填 */
  reinvest_shares?: number;
}

/** 交易编辑响应 data（后端组装的 Money 反算字段） */
export interface LedgerTransactionUpdateResult {
  id: number;
  quantity: number;
  price: number;
  amount: number;
  fee: number;
  trade_date: string | null;
  confirm_date: string | null;
  notes: string | null;
  import_hash: string | null;
  /** 分红方式；非分红行 / 后端未解析时为 null */
  dividend_mode: DividendMode | null;
  /** 配对买入的净值（元）；非再投为 null */
  reinvest_nav: number | null;
  /** 配对买入的份额（份）；非再投为 null */
  reinvest_shares: number | null;
}

/** 获取账户概览卡片数据 */
export function getLedgerSummary(ledgerId: number) {
  return http.request("get", `/api/ledgers/${ledgerId}/summary/`);
}

/** 获取账户持仓明细（分页；search 按名称/代码模糊匹配，#982） */
export function getLedgerPositions(
  ledgerId: number,
  params: { page: number; per_page: number; search?: string }
) {
  return http.request("get", `/api/ledgers/${ledgerId}/positions/`, { params });
}

/** 获取账户交易记录（分页；search 按名称/代码模糊匹配，#982） */
export function getLedgerTransactions(
  ledgerId: number,
  params: { page: number; per_page: number; search?: string }
) {
  return http.request("get", `/api/ledgers/${ledgerId}/transactions/`, {
    params
  });
}

/** 编辑持仓 */
export function updateLedgerPosition(
  ledgerId: number,
  positionId: number,
  data: LedgerPositionUpdateInput
) {
  return http.request<ApiResponse<Position>>(
    "patch",
    `/api/ledgers/${ledgerId}/positions/${positionId}/`,
    { data }
  );
}

/** 删除持仓（可选级联删除交易） */
export function deleteLedgerPosition(
  ledgerId: number,
  positionId: number,
  deleteTransactions = false
) {
  return http.request(
    "delete",
    `/api/ledgers/${ledgerId}/positions/${positionId}/`,
    {
      params: { delete_transactions: deleteTransactions }
    }
  );
}

/** 编辑交易 */
export function updateLedgerTransaction(
  ledgerId: number,
  transactionId: number,
  data: LedgerTransactionUpdateInput
) {
  return http.request<ApiResponse<LedgerTransactionUpdateResult>>(
    "patch",
    `/api/ledgers/${ledgerId}/transactions/${transactionId}/`,
    { data }
  );
}

// ── 持仓聚合视图（#1101 场外基金 / #1132 场内证券 共用）──
// 后端两品类共用 services/position/position_aggregation.py，返回结构完全一致，故前端类型统一为 Aggregation*。
// 金额字段单位均为「分」（整数），前端展示需 /100 转「元」交给 MoneyDisplay；
// 份额字段 quantity 为 Position.quantity 原始最小单位（份×10000），前端需 /10000 转可读份额。

/**
 * 聚合维度。
 * #1133 收敛：原 'app'（交易前端）维度已移除——其本质即销售机构，与 'institution' 重复。
 */
export type AggregationDimension = "product" | "institution";

/** 聚合排序字段（后端白名单校验，勿传其它值） */
export type AggregationSort =
  "market_value" | "quantity" | "name" | "symbol" | "return_pct";

/** 聚合查询参数 */
export interface AggregationQuery {
  dimension?: AggregationDimension;
  sort?: AggregationSort;
  order?: "asc" | "desc";
  /** 页码，从 1 开始 */
  page?: number;
  /** 每页条数；传 0 或负数表示不分页（返回全量） */
  page_size?: number;
  /** 名称/代码模糊搜索 */
  keyword?: string;
  /** 基金小类名精确筛选；'__none__' 表示「未分类」 */
  fund_type?: string;
  /** 证券类型（asset_type）精确筛选：stock/etf/bond；基金侧不传 */
  asset_type?: string;
}

/** 聚合来源项：product 维度的 sources 与 institution 维度的 items 共用同一形状 */
export interface AggregationSource {
  /** 产品代码（institution 维度的 items 也需展示产品名与代码，故后端一并下发） */
  symbol?: string;
  /** 产品名称 */
  name?: string | null;
  ledger_id: number;
  ledger_name: string | null;
  /** 销售机构名（AMAC 权威全称，真实完整；账户未关联机构时为 null） */
  institution_name?: string | null;
  /** 销售机构常用别名（支付宝/天天基金等），仅作辅助提示，不替代全称 */
  institution_alias?: string | null;
  /** 市值（分，整数） */
  market_value_cents: number;
  /** 份额（最小单位 份×10000） */
  quantity: number;
  /** 参考净值（元，后端已由 0.0001 元单位换算） */
  nav_yuan?: number | null;
  /** 基金小类名（股票型/混合型/债券型等；未收录为 null，展示「未分类」） */
  fund_type?: string | null;
  /** 成本（分，整数） */
  cost_cents?: number;
  /** 持仓盈亏（分，整数，= 市值 - 成本） */
  pnl_cents?: number;
  /** 持仓收益率（0.25 表示 25%）；无成本时为 null */
  return_pct?: number | null;
  /** 份额日期 / 快照日期 YYYY-MM-DD（导入对账日期；非快照导入时为 null） */
  snapshot_date?: string | null;
  /** 基金管理人（快照导入溯源字段） */
  fund_manager?: string | null;
  /** 分红方式（现金分红 / 红利转投） */
  dividend_preference?: string | null;
  /** 基金账户号 */
  fund_account?: string | null;
  /** 交易账户号 */
  trade_account?: string | null;
}

/** product 维度分组：按产品代码聚合 */
export interface AggregationProductGroup {
  symbol: string;
  name: string;
  /** 市值（分，整数） */
  market_value_cents: number;
  /** 份额合计（最小单位 份×10000） */
  quantity: number;
  /** 参考净值（元） */
  nav_yuan?: number | null;
  /** 基金小类名（股票型/混合型等；未收录为 null，展示「未分类」） */
  fund_type?: string | null;
  /** 成本合计（分，整数） */
  cost_cents?: number;
  /** 持仓盈亏合计（分，整数） */
  pnl_cents?: number;
  /** 持仓收益率（0.25 表示 25%）；无成本时为 null */
  return_pct?: number | null;
  /** 份额日期：取该分组下最早的一笔，代表数据最滞后的部分 */
  snapshot_date?: string | null;
  /** 基金管理人 */
  fund_manager?: string | null;
  /** 分红方式（现金分红 / 红利转投） */
  dividend_preference?: string | null;
  sources: AggregationSource[];
}

/** institution 维度分组：按销售机构聚合（key 为 sales_institution_id，无关联为 "unknown"） */
export interface AggregationInstitutionGroup {
  key: number | "unknown";
  /**
   * 机构中文名。由后端 join AMAC 名录直接给出，
   * 前端**禁止**再拼「销售机构 #id」这类占位文案（#1133）。
   */
  institution_name: string;
  /** 市值（分，整数） */
  market_value_cents: number;
  /** 成本合计（分，整数） */
  cost_cents?: number;
  /** 持仓盈亏合计（分，整数） */
  pnl_cents?: number;
  /** 持仓收益率；无成本时为 null */
  return_pct?: number | null;
  items: AggregationSource[];
}

/** 聚合结果（GET /api/ledgers/{fund,securities}-aggregation/） */
/** 资产构成单项：某基金类型的市值合计与产品数（供环形图/饼图展示占比） */
export interface AggregationTypeBreakdownItem {
  name: string;
  market_value_cents: number;
  count: number;
}

export interface AggregationResult {
  /** 汇总市值（分，整数） */
  total_market_value_cents: number;
  dimension: AggregationDimension;
  groups: AggregationProductGroup[] | AggregationInstitutionGroup[];
  /** 分组总数（分页前的全量条数） */
  total: number;
  /** 当前页码 */
  page: number;
  /** 每页条数 */
  page_size: number;
  /** 总页数 */
  total_pages: number;
  /**
   * 数据日期：全部持仓中**最早**的快照日（最滞后的一笔），对外展示最诚实。
   * 全部持仓均无快照记录（纯手动录入）时为 null。
   */
  snapshot_date: string | null;
  /** 最近的快照日；与 snapshot_date 不等时，说明各账户数据存在时间差 */
  snapshot_date_latest: string | null;
  /**
   * 🔄 净值日期（NavService 取到的最新净值日期）。
   *
   * 与 snapshot_date（份额日期）可能分叉：
   * - snapshot_date = 用户导入对账单时的份额日期
   * - nav_date = DailyWorth 表中最新净值的日期
   *
   * 前端可据此做双日期展示，诚实表达数据口径。
   * 无基金/货基持仓或 NavService 无数据时为 null。
   */
  nav_date: string | null;
  /**
   * 基金小类分布（基于全量该类资产，不受 keyword/fund_type 筛选影响），
   * 供前端动态生成类型 Tab：只显示有产品的分类（#1224）。键为小类名，值为产品数。
   */
  fund_type_counts?: Record<string, number>;
  /** 未分类（fund_type 为 null）的产品数 */
  fund_type_unclassified_count?: number;
  /** 资产构成：按基金类型聚合的市值分布（供环形图/饼图展示占比，基于全量持仓） */
  fund_type_breakdown?: AggregationTypeBreakdownItem[];
}

/**
 * 获取场外基金（含 E 账户）聚合视图。
 * 缺省：dimension=product、sort=market_value、order=desc、page=1、page_size=20。
 */
export function getFundAggregation(params: AggregationQuery = {}) {
  return http.request<ApiResponse<AggregationResult>>(
    "get",
    "/api/ledgers/fund-aggregation/",
    { params }
  );
}

/**
 * 获取场内证券（股票/ETF/可转债）聚合视图。
 * 返回结构与场外基金完全一致（后端共用同一聚合范式）。
 */
export function getSecuritiesAggregation(params: AggregationQuery = {}) {
  return http.request<ApiResponse<AggregationResult>>(
    "get",
    "/api/ledgers/securities-aggregation/",
    { params }
  );
}

/**
 * 逆回购到期回款（#3087 / D114）。
 *
 * 逆回购不建持仓、按孤儿流水记账，导入只带「买入」那一半；没有这条入口，
 * 在途本金只增不减（真库 4 笔全 buy，202,000.84 元），总资产会把它连同
 * 回到现金账户的那笔钱算两遍。
 *
 * 服务端口径：**整笔结清**（金额恒等于当前在途本金，不接受任意金额），
 * 利息单独成一行收益流水；重复提交会被拒（没有在途本金）。
 */
export interface SettleReverseRepoPayload {
  /** 标的代码（如 SH204001 / SZ131801），与「类现金」明细行一致 */
  symbol: string;
  /** 回款日 YYYY-MM-DD */
  settle_date: string;
  /** 利息（元，可选）。它是收益行，不是本金 */
  interest?: number;
  /**
   * 买入流水 id（= 明细行的 `lots[].id`）：多笔未回款时**必须**点名结哪一笔。
   * 缺省只在「该标的恰好剩一笔未回款」时生效。
   */
  transaction_id?: number;
}

export interface SettleReverseRepoResult {
  /** 结清的本金（元） */
  settled_amount: number;
  /** 登记的利息（元） */
  interest_amount: number;
  transaction_ids: number[];
  /** 本次结清的是哪一笔买入（缺省 = 旧接口未点名） */
  lot_id?: number | null;
}

export function settleReverseRepo(
  ledgerId: number,
  payload: SettleReverseRepoPayload
) {
  return http.request<ApiResponse<SettleReverseRepoResult>>(
    "post",
    `/api/ledgers/${ledgerId}/cash-like/reverse-repo/settle/`,
    { data: payload }
  );
}
