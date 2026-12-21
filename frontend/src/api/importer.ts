import { http } from "@/utils/http";
import type { ApiResponse } from "@/api/types";
import type { OcrHoldingRow } from "@/api/ocr";

/** 导入预览行（对齐后端 _rows_from_records 输出；提交 /confirm 时原样回传） */
export interface ImportPreviewRow {
  symbol: string;
  name: string;
  /**
   * 展示名（#2844，只读派生、不入库）：券商原文不给标的的收益行（基金红利拨入 /
   * 红利入账）靠它才看得出「这笔钱是什么」。回传 confirm 时用的仍是 `name`。
   */
  display_name: string;
  /** 资产类型（stock/fund/cash 等） */
  type: string;
  /**
   * 交易场所（`EXCHANGE` 场内 / `OTC` 场外）：后端按 `core.venues.resolve_venue`
   * 给出的**即将落库**的场所，预览显示什么、落库就是什么（#1662）。
   *
   * 只有它能让 LOF 这类「场内外都能买」的品种区分开：同一个 160222，场外申购落
   * `160222`、场内买入落 `SZ160222`，代码段判不出来，必须由这一列承载事实。
   * 预览页可对 fund / money_fund 行改写（OpTypeCell 的场所徽标），改写值随行回传。
   */
  venue?: string;
  /** 产品细分类型（如「混合型」「货币型」，仅展示用） */
  display_type: string;
  /** 标准化交易类型（小写） */
  op_type: string;
  /** 交易类型中文标签 */
  op_type_label: string;
  quantity: number;
  price: number;
  amount: number;
  fee: number;
  /** 交易日 YYYY-MM-DD；解析不出为 null（不再拿确认日冒充） */
  trade_date: string | null;
  /** 确认日期 YYYY-MM-DD，解析不出为 null；与 trade_date 分列，不得互相冒充 */
  confirm_date?: string | null;
  account_name: string;
  /** 回传 confirm 用：缺了它落库不挂账户且去重失效（#1010） */
  ledger_id: number | null;
  /** 平台交易流水号 */
  contract_id: string;
  is_cash_transfer: boolean;
  /** 解析错误信息；正常行为 null */
  error: string | null;
  import_hash: string;
  is_duplicate: boolean;
  /** 重复原因：hash=精确指纹命中 / near=跨来源近似命中（手动刷新判重时下发） */
  duplicate_reason?: string;
  /** 命中的本地流水摘要（id / 确认日 / 金额），供结果页说明「和哪一笔重复」 */
  duplicate_of?: { id: number; confirm_date: string; amount: number };
  /** 配置目标（现金类默认 liquid，其余 null） */
  allocation: string | null;
  /** 关联交易组 id（同一笔交易的配对行共享） */
  link_group_id: string | null;
  /**
   * 配对交叉校验提示（如「税率不符」）：只提示、不影响入库。
   * 无提示时是**空串**而不是 null（后端 `rec.link_warning or ''`）。
   */
  link_warning: string;
  /** 被配对规则消费（非空 = 不入账：效果已由同组主记录覆盖） */
  consumed_by: string;
  /** #3643 后续 记忆链①：本行代码由名称记忆自动补上（预览页显示「自动匹配」成功态
   *  tag，汇总条报「已自动匹配 N 行」）。只是来源标记，回传 confirm 不影响落库。 */
  alias_matched?: boolean;
  /**
   * 批内「同日同标同额」疑似重复的提示文案（**只提醒，不拦导入**）。
   * 与 `is_duplicate` 严格分开：后者在 commit 里等于「跳过不落库」，而这条
   * 只是告诉用户「这批里还有一行长得一样」，删不删由用户自己决定。
   */
  duplicate_warning?: string;
  /** 疑似重复的批内行号（1-based，与表格首列一致）；无提示时不存在 */
  duplicate_of_row?: number;
  /** 原始成交金额（同花顺专用） */
  trade_amount: number;
  /** 净发生金额绝对值（同花顺专用） */
  net_amount: number;
  /** 原始中文操作类型 */
  notes: string;
  source: string;
  /** 份额/净值是否为系统自动推算 */
  is_calculated: boolean;
  /**
   * 净值来源：'' = 源列原值，'implied' = 由「金额 ÷ 份额」反推并覆盖。
   * 券商净值列常只给 2 位（如 0.93），而份额 ÷ 金额能反推 4 位（0.9316），
   * 后端在容差内用反推值提精度——它同时决定入库后的持仓成本价。
   * 见后端 `importer/value_consistency`。
   */
  nav_basis?: string;
  /**
   * 金额 / 份额 / 净值**三值矛盾**的提示（后端判定，带具体数字）。
   * 非空 = 这三个数字里至少有一个是错的，后端**没有**改动任何值，等用户核对。
   * 与 `link_warning`（配对税额存疑）不是一回事，勿混用。
   */
  nav_warning?: string;
}

/** 确认入库行（POST /api/importers/confirm/）。后端 commit_from_preview 除 symbol 硬索引外
 *  全部字段 .get() 兜底（缺省 = 不跳过 / 0 / 空串 / null），故仅 symbol 必填：
 *  解析预览行（ImportPreviewRow）与 OCR 识别候选行（剥 kind 后）均可直接回传。 */
export interface ImportConfirmRow {
  symbol: string;
  name?: string;
  type?: string;
  /**
   * 交易场所（`EXCHANGE` / `OTC`）：预览页确认过的值**原样回传**。
   * 缺了它，`commit_from_preview` 只剩 `type` 一个信号 —— 场内买入的 LOF 会被
   * 当场外落成裸码（#1662，2026-12-08 160222 实测）。
   */
  venue?: string;
  op_type?: string;
  quantity?: number;
  price?: number;
  amount?: number;
  fee?: number;
  trade_date?: string | null;
  confirm_date?: string | null;
  account_name?: string;
  /** 缺了它落库不挂账户且去重失效（#1010） */
  ledger_id?: number | null;
  contract_id?: string;
  is_cash_transfer?: boolean;
  error?: string | null;
  import_hash?: string;
  is_duplicate?: boolean;
  /** #1882：疑似重复且被用户勾选保留 → 后端按「真插入」落库（仅 is_duplicate 行有意义） */
  keep_duplicate?: boolean;
  allocation?: string | null;
  source?: string;
  net_amount?: number;
}

/** 解析阶段未能纳入导入的行（#2854：未知操作名 / 行解析失败） */
export interface ImportParseError {
  /** 源文件行号（表头占第 1 行） */
  line: number;
  field: string | null;
  message: string;
  /** 券商原文操作名，便于用户按名字定位 */
  raw_value: string | null;
}

/** 文件解析响应（对齐后端 /parse/） */
export interface ImportParseResponse {
  data: ImportPreviewRow[];
  total: number;
  error_count: number;
  duplicate_count: number;
  cash_transfer_count: number;
  /** #2854 行数对账：源文件数据行数 / 解析错误数 / 有意忽略数 */
  parse_error_count: number;
  parse_errors: ImportParseError[];
  source_row_count: number | null;
  ignored_row_count: number;
  /** 模板/券商兼容性提示（后端按模板差异下发；无提示时缺省） */
  compatibility_warning?: string | null;
  message: string;
}

/** 确认导入的单条错误（对齐 commit_from_preview 的 errors 项） */
export interface ImportErrorItem {
  symbol: string;
  name: string;
  error: string;
}

/** 确认导入统计（对齐 commit_from_preview 返回 dict） */
export interface ImportCommitResult {
  imported: number;
  skipped: number;
  orphan_count: number;
  errors: ImportErrorItem[];
  /** 银证转账在关联现金账户侧生成的反向记录数（#1010） */
  cash_transfers_created: number;
  /** 勾选保留的疑似重复行实际入库数（#1882 决策 (a) 真插入） */
  kept_duplicates: number;
  /** 勾选保留但被去重规则拦截数（此前已保留过，幂等跳过，#1882） */
  kept_duplicates_blocked: number;
  /**
   * 落库前复核拦截的近似重复条数：预览判重后字段又变 / 草稿过期所致。
   * 前端在预览可交互阶段已调 refresh-duplicates 尽力前移判重，这里是最后一道防线——
   * 非 0 必须在结果页如实呈现，不能静默塞进 skipped（2026-12-14 导入 0 条事故）。
   */
  dup_blocked: number;
}

/** 预览行判重刷新响应（POST /api/importers/refresh-duplicates/） */
export interface RefreshDuplicatesResponse {
  data: {
    /** 已就地更新 is_duplicate / duplicate_reason / duplicate_of / import_hash 的预览行 */
    rows: ImportPreviewRow[];
    duplicate_count: number;
  };
  message: string;
}

/** 确认导入响应 */
export interface ImportCommitResponse {
  data: ImportCommitResult;
  message: string;
}

/** 持仓导入确认响应（holding_import）：返回本次 upsert 至 positions 的条数 */
export interface HoldingImportResponse {
  data: {
    imported: number;
    [key: string]: unknown;
  };
  message?: string;
}

/** 解析上传的交易文件，返回预览数据 */
export function parseFile(
  file: File,
  template: string,
  ledgerId: number | null
) {
  const formData = new FormData();
  formData.append("file", file);
  // 构建查询参数
  const params = new URLSearchParams();
  params.set("template", template);
  if (ledgerId) {
    params.set("ledger_id", String(ledgerId));
  }
  return http.request<ImportParseResponse>(
    "post",
    `/api/importers/parse/?${params.toString()}`,
    {
      data: formData,
      headers: { "Content-Type": "multipart/form-data" },
      // 全局 10s 对文件解析不够（#3910）：pdfplumber 逐页抽表，一份 14 页支付宝对账单
      // 实测 11.8 秒，10 页以上的对账单必然先被前端判超时——而服务端仍在解析、结果丢弃，
      // 用户只能反复重试。这里单独放宽到 60s，与「单次上传最大页数」的量级对齐。
      timeout: 60000
    }
  );
}

/** 预览行判重刷新（补码 / 改关键字段后调用，把重复判定前移到用户可见阶段） */
export function refreshDuplicates(rows: ImportPreviewRow[]) {
  return http.request<RefreshDuplicatesResponse>(
    "post",
    "/api/importers/refresh-duplicates/",
    {
      data: { rows }
    }
  );
}

/** 确认导入选中的交易记录（预览行原样回传，后端按 is_duplicate/error 分流） */
export function confirmImport(rows: ImportConfirmRow[]) {
  return http.request<ImportCommitResponse>("post", "/api/importers/confirm/", {
    data: rows
  });
}

/** 确认导入持仓快照（holding_import）：SET 语义 upsert 至 positions，不建交易流水（#1018） */
export function confirmHoldingImport(rows: OcrHoldingRow[]) {
  return http.request<HoldingImportResponse>(
    "post",
    "/api/importers/holdings/confirm/",
    {
      data: rows
    }
  );
}

/** #3643 后续 补码抽屉「确认即记忆」的单项（名称 → 代码 + 落库品类） */
export interface ProductAliasItem {
  name: string;
  symbol: string;
  asset_type?: string;
  source?: string;
}

/**
 * #3643 后续 补码抽屉确认匹配后把「名称 → 代码」写进名称记忆表。
 *
 * 调用方**不 await**（fire-and-forget）：记忆是加速器，写不进去只损失下次解析的
 * 自动命中，不能阻塞本次补码的成功态或导入。
 */
export function rememberProductAliases(items: ProductAliasItem[]) {
  return http.request<ApiResponse<{ written: number }>>(
    "post",
    "/api/importers/aliases/",
    {
      data: { items }
    }
  );
}

/**
 * 按名称猜测基金代码（`POST /api/importers/guess-codes/`，**只读、不写库**）。
 *
 * 补码抽屉在「普通搜索没有满意结果」时按需调用。候选来自两路：
 * 本地基金索引（`source='local'`）与东财联想兜底（`source='eastmoney'`），
 * 两路过的是同一套闸门，故 `score` 可比。
 *
 * **`confident` 只表示「建议可信度够高」，不代表可以直接落库**：所有候选都要
 * 用户点选确认（默认不勾选、可改），写码仍走抽屉既有的 `applyMatch`。
 */
export interface FundCodeGuess {
  code: string;
  name: string;
  /** 相似度 0~1 */
  score: number;
  /** 与次优候选的分差；`confident` 由它决定 */
  gap: number;
  /** 榜首且与次优拉开足够差距 → 前端画「建议」chip */
  confident: boolean;
  /** 候选来源：本地索引 / 东财联想 */
  source: "local" | "eastmoney";
}

/** 猜测响应的 `data`：键是**原始产品名**（与入参逐字一致），无候选的名称不出现 */
export interface FundCodeGuessData {
  guesses: Record<string, FundCodeGuess[]>;
}

/**
 * 按名称批量猜代码。
 *
 * 调用方**必须**把它当可选增强：后端对上游异常已全部降级为空候选，但网络本身
 * 仍可能失败——失败时保持「普通搜索结果」即可，不得因此打断补码流程。
 */
export function guessFundCodes(names: string[]) {
  return http.request<ApiResponse<FundCodeGuessData>>(
    "post",
    "/api/importers/guess-codes/",
    { data: { names } }
  );
}

// ── 卖出前兜底（D152 第 4 点；设计 docs/working-notes/lof-arbitrage-entry-flow-2026-12-06.md §4）──

/**
 * 一条「本次卖出在场内解释不了、场外却有同码余额」的提案。
 *
 * **只读派生，不对应任何表**：端点不写库。用户确认后由前端调**真实转托管接口**补两腿，
 * 再提交导入——因为四道门都只是必要条件（「场外底仓 + 场内漏记买入」同样满足），
 * 自动补会把真实买入抹成转托管。
 */
export interface SellGapProposal {
  /** 在提交行数组里的下标（回填确认用） */
  index: number;
  /** 场外裸码，如 161715 */
  symbol: string;
  /** 场内形态，如 SZ161715 */
  exchange_symbol: string;
  name: string;
  ledger_id: number;
  sell_date: string;
  /** 本次卖出份额 */
  sell_quantity: number;
  /** 场内解释不了的份额 */
  gap: number;
  /** 可转的场外持仓 id（转托管接口要它） */
  otc_position_id: number;
  /** 该持仓当前余额（份） */
  otc_quantity: number;
  /** 建议转多少 = min(缺口, 余额) */
  transfer_quantity: number;
  /** 转完仍缺多少（>0 表示转完还会落孤儿，必须让用户看见） */
  short_by: number;
  /** no_exchange_buy = 场内一笔买入都没有；insufficient = 买过但不够 */
  reason: "no_exchange_buy" | "insufficient_exchange_buy";
  /** 缺省到账日（卖出日前一个交易日），用户可改 */
  suggested_transfer_date: string;
  today: string;
}

/** 卖出前兜底检查（只读）：POST /api/importers/sell-gap/ */
export function checkSellGaps(rows: ImportConfirmRow[]) {
  return http.request<
    ApiResponse<{ proposals: SellGapProposal[]; as_of: string }>
  >("post", "/api/importers/sell-gap/", { data: { rows } });
}
