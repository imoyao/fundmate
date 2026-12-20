// src/api/strategyEngine.ts
/**
 * 策略引擎（#2224 / #2225 / #2237）接口封装。
 *
 * WHY 单独成文件
 *     `@/api/strategy` 里的「策略」是**投资风格标签**（用户自己给持仓打的标签，
 *     如「核心仓」「卫星仓」），与这里的「策略引擎」完全是两件事。塞进同一个文件
 *     会让后来者以为两者同源，进而写出错误的调用。故本文件独立命名 `strategyEngine`。
 *
 * 类型放在本文件内（项目规则：本文件专属类型不放 `api/types.d.ts`）。
 *
 * 合规
 *     后端只产出**客观事实**（「趋势成立」「偏离 6.2 个百分点」），不含投资建议。
 *     前端只陈列，不得把 `reason` 加工成建议语气。
 */
import { REPEAT_ARRAY_SERIALIZER } from "@/utils/http/repeatParams";
import { http } from "@/utils/http";

/** 策略引擎端点前缀（与 allocation 共用 `/api/strategy/` 前缀，故 BASE_URL 不带 engine） */
const BASE_URL = "/api/strategy/";

/**
 * 诊断页三个端点的单独超时（毫秒）。
 *
 * 真库 157 个持仓 / 588 笔流水实测：strategies≈0s、diagnosis≈2s、behavior 6～13s，
 * 全局默认 10s（utils/http/index.ts）会把慢的那次误报成「诊断信号加载失败」——
 * 后端其实返回 200（2026-12-10 日志实测）。这里按接口放宽；失败仍由 composable
 * 按字段降级，绝不把超时伪装成 0 / 空。
 */
const DIAGNOSIS_TIMEOUT_MS = 30000;

/** 信号动作：规则被触发的**客观状态**，不是投资建议 */
export type SignalAction = "buy" | "hold" | "reduce" | "sell" | "watch";

/** 目标配比 —— 单个标的（对齐 `services/strategy_engine/allocation.compute_deviation` 的 items[]） */
export interface AllocationItem {
  symbol: string;
  /** 展示名；后端按 symbol 聚合持仓时取到的名称 */
  name: string;
  /** 品类（与 positions.asset_type 同源）；空串或非白名单品类不生成详情页链接 */
  asset_type?: string;
  /** 市值（分，已折 CNY） */
  market_value_cents: number;
  /** 当前占比（百分点） */
  weight_pct: number;
  /** 目标占比（百分点）；**null = 该标的未设目标** */
  target_pct: number | null;
  /** 偏离（百分点，正 = 高于目标）；未设目标时为 null */
  deviation_pct: number | null;
  /** 偏离绝对值是否达到阈值。**未设目标恒为 false**——「没定规矩」不算「违反规矩」 */
  breached: boolean;
}

/** 目标配比响应体（GET / PUT 共用；PUT 多一个 saved_count） */
export interface AllocationData {
  /** 持仓总市值（分） */
  total_value_cents: number;
  /** 本次使用的偏离阈值（百分点） */
  threshold_pct: number;
  /** 已设目标的标的数 */
  configured_count: number;
  /** 目标占比之和（百分点，只作提示，不强制 100） */
  target_sum_pct: number;
  items: AllocationItem[];
  /** 越线标的数 */
  breached_count: number;
  /** 仅 PUT 返回：本次落库条数 */
  saved_count?: number;
}

/** PUT 的单条入参（对齐后端 AllocationItemIn） */
export interface AllocationTargetInput {
  symbol: string;
  /** 目标占比（百分点，0~100） */
  target_weight: number;
  notes?: string;
}

/** 策略元信息（对齐 `strategy_engine/diagnosis.list_strategies`） */
export interface EngineStrategyMeta {
  code: string;
  name: string;
  /** 策略族：timing / valuation / allocation / behavior */
  family: string;
  summary: string;
  /** 心法 / 纪律一句话 */
  discipline: string;
  params: Record<string, unknown>;
  required_data: string[];
}

/** 单条信号（对齐 `contracts.Signal.to_dict`） */
export interface EngineSignal {
  strategy_code: string;
  symbol: string;
  action: SignalAction;
  /** 状态机状态；P0 阶段不落库，仅作语义标记 */
  state: string;
  /** 后端保证是**客观陈述**，前端原样展示 */
  reason: string;
  metrics: Record<string, unknown>;
  /** 数据日期 YYYY-MM-DD；无数据时为 null */
  as_of: string | null;
  /**
   * 该状态自哪天起（后端快照 `changed_on`，P1-2）。
   *
   * `null` = 没有快照记录（首次运行前、或该标的长期 `watch`）——**此时不渲染「自 X 日起」
   * 这句话**，不为用户猜一个起始日出来。
   */
  state_since?: string | null;
}

/** 单个标的的诊断结果 */
export interface DiagnosisItem {
  symbol: string;
  name: string;
  asset_type: string;
  /** 取到的行情点数；0 表示完全没有序列 */
  sample_size: number;
  as_of: string | null;
  /** false = 样本不足，此时 signals 里的结论不可信，须明示而非显示 0 */
  data_sufficient: boolean;
  signals: EngineSignal[];
}

/** 持仓诊断响应体 */
export interface DiagnosisData {
  family_id: number;
  holding_count: number;
  items: DiagnosisItem[];
}

/** 单个标的的行为画像（对齐 `behavior_profile.BehaviorProfile.to_dict` + 后端补 name） */
export interface BehaviorProfile {
  symbol: string;
  name: string;
  trade_count: number;
  /** 平均持有天数；数据不足为 null */
  avg_hold_days: number | null;
  /** 追涨买入占比（%）；数据不足为 null */
  chase_buy_ratio: number | null;
  /** 盈利卖出占比（%）；数据不足为 null */
  profitable_sell_ratio: number | null;
  /** 提前卖出的机会成本（元）。**可能为负**：负数表示提前卖出反而躲过了下跌，须如实显示 */
  early_exit_cost: number | null;
  /**
   * 卖出时机拆分（2026-12-10 重设计）：两桶**恒 ≥ 0**，方向语义由字段名承载，
   * 展示层不再消费带符号的 `early_exit_cost`。无已配对卖出时四个字段都为 null。
   */
  early_exit_dodge_amount: number | null;
  /** 卖后净值更低的笔数（躲过下跌） */
  early_exit_dodge_count: number | null;
  early_exit_gain_amount: number | null;
  /** 卖后净值更高的笔数（少赚） */
  early_exit_gain_count: number | null;
  classified_as: string;
  /** 分类中文标签，如「趋势交易」「长期持有」；样本不足时后端给「样本不足，暂不判定」 */
  classified_label: string;
  evidence: Record<string, unknown>;
}

/** 行为反推响应体 */
export interface BehaviorData {
  family_id: number;
  profiles: BehaviorProfile[];
  summary: {
    symbol_count: number;
    total_early_exit_cost: number;
    /**
     * 卖出时机拆分（躲过下跌 / 少赚两桶，恒 ≥ 0）+ 基准日。
     * 全部标的都没有已配对卖出 ⇒ null，前端显「—」而非 ¥0。
     * `window_end` 就是「从什么时候不卖」的答案：口径说明必须显性展示它。
     */
    early_exit_split: {
      dodge_amount: number;
      dodge_count: number;
      gain_amount: number;
      gain_count: number;
      window_end: string | null;
    } | null;
    avg_hold_days: number | null;
    avg_chase_buy_ratio: number | null;
    dominant_style: string;
    dominant_label: string;
    /**
     * 账户实际收益 vs「每笔买入后拿到今天」的**完整对照**（P1-1）。
     *
     * 后端 `account_actual_vs_hold` 返回的是对象而非裸数字：
     * `diff_pct` 才是「拿住不动差多少」的百分点值，`sample` 给出可复算样本。
     * 这里若写成 `number`，真机上 `.toFixed()` 会抛错并让整张诊断卡停止渲染
     * （2026-12-07 真机复现），所以类型必须如实描述契约。
     */
    actual_vs_hold?: {
      actual_return_pct: number;
      hold_to_end_pct: number;
      diff_pct: number;
      sample: {
        trade_count: number;
        symbol_count: number;
        buy_cost: number;
        end_value: number;
        window_end: string;
      };
    } | null;
  };
}

/**
 * 目标配比：当前占比 vs 目标占比（对齐 `GET /api/strategy/allocation/`）。
 *
 * @param threshold 偏离阈值（百分点，0~100）；不传用后端默认 5
 * @param portfolioId 组合作用域；`null` / 不传 = 家庭级默认目标
 */
export function getAllocation(threshold?: number, portfolioId?: number | null) {
  return http.request<{ data: AllocationData; message: string }>(
    "get",
    `${BASE_URL}allocation/`,
    { params: { threshold, portfolio_id: portfolioId ?? undefined } }
  );
}

/**
 * 整体覆盖式保存目标配比（对齐 `PUT /api/strategy/allocation/`）。
 *
 * 提交列表即最终状态：未出现在列表里的旧目标会被后端移除，`items: []` 等价清空。
 * `portfolio_id` 走 query：作用是「这次覆盖的是哪一套目标」，与列表内容无关，
 * 放进 body 会让「空列表 = 清空这一档」和「切档」两个语义混在一个字段里。
 */
export function saveAllocation(
  items: AllocationTargetInput[],
  portfolioId?: number | null
) {
  return http.request<{ data: AllocationData; message: string }>(
    "put",
    `${BASE_URL}allocation/`,
    { params: { portfolio_id: portfolioId ?? undefined }, data: { items } }
  );
}

/** 清空目标配比（对齐 `DELETE /api/strategy/allocation/`），幂等 */
export function clearAllocation(portfolioId?: number | null) {
  return http.request<{ data: { cleared_count: number }; message: string }>(
    "delete",
    `${BASE_URL}allocation/`,
    { params: { portfolio_id: portfolioId ?? undefined } }
  );
}

/**
 * 当前数据条件下可运行的策略及其元信息（对齐 `GET /api/strategy/engine/strategies/`）。
 * 供前端把 `strategy_code` 翻译成人话的策略名。
 */
export function getEngineStrategies() {
  return http.request<{ data: EngineStrategyMeta[]; message: string }>(
    "get",
    `${BASE_URL}engine/strategies/`,
    undefined,
    { timeout: DIAGNOSIS_TIMEOUT_MS }
  );
}

/**
 * 持仓诊断（对齐 `GET /api/strategy/engine/diagnosis/`），只读、实时计算。
 *
 * @param codes 策略 code 列表；**不传 = 后端「当前可运行的全部策略」**。
 *
 * 三条刻意的口径：
 * 1. `codes` 为 `undefined` 时不带 `strategy` 参数——「全选」是 UI 概念，传全部 code
 *    要先等 `GET /strategies/` 回来，首屏会变成两次串行请求；
 * 2. `codes` 为**空数组**时同样不带参数，且调用方（composable）根本不会走到这里：
 *    后端 `getlist('strategy') or None` 会把空数组翻成「全量」，语义正好相反，
 *    所以「用户清空勾选」必须在前端短路上处理成「筛选后无匹配」；
 * 3. 数组必须按 `repeat` 序列化（见 `REPEAT_ARRAY_SERIALIZER`）。
 */
export function getEngineDiagnosis(codes?: string[]) {
  const params = codes && codes.length > 0 ? { strategy: codes } : {};
  return http.request<{ data: DiagnosisData; message: string }>(
    "get",
    `${BASE_URL}engine/diagnosis/`,
    { params, paramsSerializer: REPEAT_ARRAY_SERIALIZER },
    { timeout: DIAGNOSIS_TIMEOUT_MS }
  );
}

/**
 * 单标的诊断（对齐 `GET /api/strategy/engine/diagnosis/?symbol=`，后端走 `diagnose_symbol`）。
 *
 * 为什么不用 `getEngineDiagnosis([symbol])`：那个参数是**策略 code**（`strategy=`），
 * 传标的代码会被后端当成未知策略静默忽略，结果变成「跑全量策略、看全部持仓」——
 * 既贵又答错问题。单标的请走本函数。
 *
 * 两点形状差异（后端 `symbol=` 分支的既有行为，前端如实适配）：
 * 1. `data` 是**单个 `DiagnosisItem`**，不是 `{items}`；
 * 2. `symbol=` 分支不经 `attach_state_since`，`state_since` 为 `undefined` ⇒
 *    详情页不渲染「自 X 日起」，不为用户猜一个起始日。
 */
export function getEngineDiagnosisForSymbol(symbol: string) {
  return http.request<{ data: DiagnosisItem; message: string }>(
    "get",
    `${BASE_URL}engine/diagnosis/`,
    { params: { symbol } },
    { timeout: DIAGNOSIS_TIMEOUT_MS }
  );
}

/** 行为反推画像（对齐 `GET /api/strategy/engine/behavior/`），只陈述用户自己的历史事实 */
export function getEngineBehavior() {
  return http.request<{ data: BehaviorData; message: string }>(
    "get",
    `${BASE_URL}engine/behavior/`,
    undefined,
    { timeout: DIAGNOSIS_TIMEOUT_MS }
  );
}

/**
 * 跑一次提醒扫描并写入站内通知（对齐 `POST /api/strategy/engine/reminders/refresh/`）。
 *
 * 一次调用内部跑两段扫描：**配比偏离** + **策略状态跃迁**。
 * 响应三键：`created = allocation_created + signal_created`（`created` 保持向后兼容，
 * 老调用方读它仍得总数）；两个分项互不串味，提示文案要分开说。
 *
 * 幂等：后端按 `dedup_key`（含日期）去重，同一天重复调用不会刷屏。
 *
 * @param threshold 偏离阈值（百分点，0~100）；**只作用于配比段**，信号段不吃阈值。
 */
export function refreshStrategyReminders(threshold?: number) {
  return http.request<{
    data: {
      created: number;
      allocation_created: number;
      signal_created: number;
    };
    message: string;
  }>("post", `${BASE_URL}engine/reminders/refresh/`, { params: { threshold } });
}
