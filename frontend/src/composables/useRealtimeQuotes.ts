import {
  ref,
  onActivated,
  onBeforeUnmount,
  onDeactivated,
  type Ref
} from "vue";
import {
  calculateHoldingsValuation,
  type Holding,
  type ValuationItem,
  type ValuationSummary
} from "@/utils/valuationEngine";
import { http } from "@/utils/http";
import { formatDate } from "@/utils/date";
import {
  isAfterTradingClose,
  msUntilTradingOpen,
  shouldFetchRealtimeQuotes
} from "@/utils/marketHours";

const STORAGE_KEY = "duoduobei_realtime_quotes_enabled";
const REFRESH_INTERVAL_KEY = "duoduobei_realtime_quotes_interval";

/**
 * 平台级总闸（issue #826：双层估值开关的平台级部分）。
 * 后端经 env `REALTIME_QUOTES_ENABLED` 配置并经 GET /api/utils/config/ 下发：
 * 数据源压力过大或合规收紧时，运维改 env 即可一键关闭全站实时估值，无需发版。
 * 平台级为总闸：关闭时强制停轮询、toggle() 无效；打开时按用户级 localStorage 偏好运行。
 *
 * 模块级缓存 + 请求去重：各消费页（探市 / 自选 / 全面盘点 / …）各自实例化
 * useRealtimeQuotes，共享同一份平台开关，避免重复请求；后创建的实例可立即拿到
 * 已缓存结果。
 *
 * **为什么不把它做成单例（#1104 公共层实测后决定）**：各页的 `getHoldings` 闭包不同、
 * 取的是各自的持仓集合，合并成一个轮询就得引入「订阅者注册 + holdings 并集 + 结果按
 * symbol 回投」三层机制；而实例数早已被 keep-alive 语义天然限制为「同一时刻只有一个
 * 在跑」——只要 `onDeactivated` 停轮询到位（见文件末尾），多实例并存就只剩「一个活跃 +
 * 若干已失活」，没有并发重复请求。用单例换这份复杂度不划算（conventions §16.2 不过度工程）。
 *
 * 因此**新增消费页的正确姿势只有一个**：在页面 setup 顶层调用本组合式函数，
 * 不要绕过它自己起 setInterval——那会真的变成并发轮询。
 */
interface PlatformConfigResponse {
  data: { realtime_quotes_enabled: boolean };
  message: string;
}

let platformEnabled: boolean | null = null;
let platformConfigPromise: Promise<boolean> | null = null;

async function fetchPlatformEnabled(): Promise<boolean> {
  if (platformEnabled !== null) return platformEnabled;
  if (!platformConfigPromise) {
    platformConfigPromise = http
      .get<PlatformConfigResponse, unknown>("/api/utils/config/")
      .then(res => {
        platformEnabled = res.data.realtime_quotes_enabled;
        return platformEnabled;
      })
      .catch(() => {
        // 配置接口不可达时保守放行：保持用户级开关现状（默认开启），
        // 避免后端抖动导致前端误停所有实时估值。
        platformEnabled = true;
        return true;
      })
      .finally(() => {
        platformConfigPromise = null;
      });
  }
  return platformConfigPromise;
}

/** 可选刷新档位（秒）。默认 30s；盘中可切 15s 快速档，收盘后切 60/90s 省请求。 */
export const REFRESH_INTERVAL_OPTIONS = [15, 30, 60, 90] as const;
export const DEFAULT_REFRESH_INTERVAL = 30;

/**
 * 消费方 holdings 尚未就绪时的短重试节奏（毫秒）。
 *
 * 为什么需要它：`start()` 在页面 setup 时就被调用，而首页 `getHoldings` 依赖
 * `/api/summary/today-pnl/` 的返回——那一刻还是空数组。旧实现在空集合上直接
 * `return`，于是**第一份实时价要等 30s 后的轮询 tick**，用户观感是「进页面先呆
 * 半分钟」（#2885）。这几次短重试把等待压到秒级；用尽后仍由常规轮询兜底。
 */
export const EMPTY_HOLDINGS_RETRY_DELAYS_MS = [800, 1600, 3200, 6400] as const;

export type RefreshInterval = (typeof REFRESH_INTERVAL_OPTIONS)[number];

export interface RealtimeQuotesReturn {
  enabled: Ref<boolean>;
  toggle: (value?: boolean) => void;
  status: Ref<"idle" | "trading" | "closed" | "error">;
  items: Ref<ValuationItem[]>;
  summary: Ref<ValuationSummary | null>;
  lastUpdateTime: Ref<string>;
  refreshInterval: Ref<RefreshInterval>;
  setRefreshInterval: (seconds: RefreshInterval) => void;
  manualRefresh: () => Promise<void>;
}

function readStoredInterval(): RefreshInterval {
  const raw = localStorage.getItem(REFRESH_INTERVAL_KEY);
  const n = Number(raw);
  return (REFRESH_INTERVAL_OPTIONS as readonly number[]).includes(n)
    ? (n as RefreshInterval)
    : DEFAULT_REFRESH_INTERVAL;
}

export function useRealtimeQuotes(
  getHoldings: () => Holding[],
  getStaticPrice: (
    symbol: string
  ) =>
    | { currentPrice?: number; changePct?: number; prevClose?: number | null }
    | undefined,
  /**
   * 首访默认值（首页「最新收益」卡用 true，其余消费页不传 = 沿用历史默认关闭）。
   *
   * 只影响 **localStorage 尚无记录**时的取值：用户显式关过（存了 "false"），
   * 任何页面都照旧尊重，不会被首页偷偷打开——开关仍是**一份**全局偏好，
   * 不引入「首页专用开关」这种第二套语义。
   */
  options?: {
    defaultEnabled?: boolean;
    /**
     * 盘后收盘快照（自选页「当日盈亏」真实值）：交易日 15:00 后取一次已确认价
     * （股票收盘价 / 基金官方净值）注入 items，但不轮询、不点亮交易态
     * （status 保持 "closed"，刷新控件仍置灰）。默认关闭；自选页显式开启。
     */
    fetchClosingSnapshot?: boolean;
  }
): RealtimeQuotesReturn {
  const stored = localStorage.getItem(STORAGE_KEY);
  const enabled = ref(
    stored === null ? options?.defaultEnabled === true : stored === "true"
  );
  const status = ref<"idle" | "trading" | "closed" | "error">("idle");
  const items = ref<ValuationItem[]>([]);
  const summary = ref<ValuationSummary | null>(null);
  const lastUpdateTime = ref("");
  const refreshInterval = ref<RefreshInterval>(readStoredInterval());

  let timer: number | null = null;

  /**
   * 盘后收盘快照已取数的日期（YYYY-MM-DD）。当天只取一次，避免 keep-alive
   * 反复 onActivated 重复打行情源；跨天自然失效（新交易日重新取）。
   */
  let closingSnapshotFetchedFor: string | null = null;

  /**
   * 是否处于 keep-alive 失活态（#1104 公共层）。
   *
   * 用途只有一个：区分「组件首次挂载后触发的 onActivated」与「从缓存页切回来的
   * onActivated」——前者 setup 里已经 start() 过，再跑一次就是重复取数。
   */
  let deactivated = false;

  // 🎯 终极绝杀：直接管理状态，抛弃原本可能报错的逻辑
  // 这个 toggle 没有任何 try-catch 异步陷阱，保证点击后状态1毫秒内立刻改变
  const toggle = (value?: boolean) => {
    // 平台级总闸已确认关闭时：用户级开关整体失效，点击也不开启（issue #826）。
    // 总闸尚未确认（platformEnabled 仍为 null）时放行，配置返回后由
    // 下方 fetchPlatformEnabled().then 兜底强制关闭。
    if (platformEnabled === false) return;
    const nextEnabled = value ?? !enabled.value;
    enabled.value = nextEnabled;
    localStorage.setItem(STORAGE_KEY, String(nextEnabled));

    if (nextEnabled) {
      start(); // 开启
    } else {
      stop(); // 关闭
    }
  };

  // 仅停止轮询定时器，不清空已有行情数据（收盘/休市保留最近一次数据）
  const stopPolling = () => {
    if (timer) {
      clearInterval(timer);
      timer = null;
    }
  };

  // 本地时区日期（YYYY-MM-DD）。用 toISOString 取 UTC 日期在凌晨会跨日误判，
  // 与 realtimeDataSources.isToday 的修复保持一致；统一走公共 formatDate。
  const localDateStr = (d: Date): string => formatDate(d);

  /**
   * 交易日/时段判定结果缓存（#2338）：避免同一天内重复请求交易日历接口。
   * key = YYYY-MM-DD，value = { isTradingDay: boolean; timestamp: number }
   * TTL = 当日 23:59 过期（跨天自然失效）。
   */
  const tradingDayCache = new Map<
    string,
    {
      isTradingDay: boolean;
      timestamp: number;
    }
  >();

  /**
   * 获取交易日判定（带缓存）。
   * 成功时写入缓存；失败时不写缓存（下次重试），保守返回 false。
   */
  const getTradingDayStatus = async (dateStr: string): Promise<boolean> => {
    const cached = tradingDayCache.get(dateStr);
    if (cached) return cached.isTradingDay;

    try {
      const res = await http.get(`/api/utils/trading-days/${dateStr}/`);
      const payload = res as { data?: { is_trading_day?: boolean } } | null;
      const isTd = payload?.data?.is_trading_day === true;
      tradingDayCache.set(dateStr, {
        isTradingDay: isTd,
        timestamp: Date.now()
      });
      return isTd;
    } catch {
      // 接口失败：不写缓存，保守返回 false（避免把休市日误判为交易日）
      return false;
    }
  };

  /**
   * 统一的「能否取数」门控（#2338 A判据）：
   * - 非交易日（含法定假日）不可取
   * - 交易日但非交易时段（9:30-15:00）不可取
   * - 交易日历接口失败时**不把工作日当交易日**（保守策略：返回 false，
   *   避免接口抖动把休市日误判为交易日导致空跑）
   *
   * 供 start() / manualRefresh() / schedulePolling tick 共用，保证所有入口
   * 的休市判断口径完全一致（#2338 根因正是四条路径各自判断、口径不一）。
   */
  const canFetch = async (): Promise<boolean> => {
    const today = localDateStr(new Date());
    const isTd = await getTradingDayStatus(today);
    // 时段判定走 utils/marketHours 的纯函数：与单测同源，避免本文件再长一份
    // 内联的小时判断（#2338 的四条绕过路径就是各写一份写歪的）。
    return shouldFetchRealtimeQuotes({ now: new Date(), isTradingDay: isTd });
  };

  const isTradingDay = async (): Promise<boolean> => {
    const today = localDateStr(new Date());
    return getTradingDayStatus(today);
  };

  // 按当前档位启动盘中轮询（tick 内自行判断交易日/时段并停止）
  const schedulePolling = () => {
    stopPolling();
    timer = window.setInterval(async () => {
      // #2338：统一用 canFetch 门控，替代原有 inline 时间判断（它不查交易日历，
      // 法定假日会被误判为交易日；且与 manualRefresh/start 口径不一）
      if (!(await canFetch())) {
        stopPolling();
        status.value = "closed";
        return;
      }
      await fetchAndUpdate();
    }, refreshInterval.value * 1000);
  };

  // 切换刷新档位：持久化 + 仅盘中轮询中按新档位重启定时器（收盘/休市下次 start 自动生效）
  const setRefreshInterval = (seconds: RefreshInterval) => {
    refreshInterval.value = seconds;
    localStorage.setItem(REFRESH_INTERVAL_KEY, String(seconds));
    if (timer) {
      schedulePolling();
    }
  };

  /**
   * 单飞闸（#1860）：一轮取数在途时，后来的触发只并入这一轮，不开第二条链。
   *
   * 双触发源实证：`useWatchlistValuation` 同时监听 items 与 allItems，而 fetchData
   * 里 allItems 晚一拍才填——一次数据刷新会连开两次 manualRefresh，两条兜底链并发
   * 打外部行情源（E2E 实测 fundcomapi 60ms 内连发两枪）。双倍行情 API 只是表症，
   * 更隐蔽的是它让 E2E「切走后不再打行情接口」的正向对照在同一轮内秒过，点击落在
   * 链飞行中，空桩 JSONP 每腿 5s 的超时尾巴（fundcomapi→fundgz→qt ≈ 10s）越过
   * 3s settle 落进零请求窗口——本闸让链数回到设计值 1。
   */
  let inflightFetch: Promise<boolean> | null = null;
  /** @returns 是否真的发出了取数（`false` = 消费方 holdings 还是空集合） */
  const fetchAndUpdate = async (): Promise<boolean> => {
    if (inflightFetch) return inflightFetch;
    inflightFetch = (async () => {
      const holdings = getHoldings();
      if (holdings.length === 0) return false;
      const result = await calculateHoldingsValuation(holdings, getStaticPrice);
      items.value = result.items;
      summary.value = result.summary;
      if (result.summary?.updateTime) {
        lastUpdateTime.value = result.summary.updateTime;
      }
      if (result.summary?.source === "realtime") {
        status.value = "trading";
      } else {
        const trading = await isTradingDay();
        status.value = trading ? "error" : "closed";
      }
      return true;
    })();
    try {
      return await inflightFetch;
    } finally {
      inflightFetch = null;
    }
  };

  // ── 启动时序（#2885）：空集合短重试 + 开盘到点唤醒 ──
  let emptyRetryTimer: number | null = null;
  let emptyRetryAttempt = 0;
  let wakeTimer: number | null = null;
  /**
   * 启动轮次号：`start()` 每次自增。异步链路（查交易日历 → 排唤醒 / 排重试）
   * 在 await 之后必须复核，否则「刚 stop() 或刚失活」的实例会把定时器重新装上，
   * 出现后台空跑取数（与 `deactivated` 同一类问题，只是发生在 await 之后）。
   */
  let startToken = 0;

  const clearEmptyRetry = () => {
    if (emptyRetryTimer !== null) {
      window.clearTimeout(emptyRetryTimer);
      emptyRetryTimer = null;
    }
  };

  const clearWakeTimer = () => {
    if (wakeTimer !== null) {
      window.clearTimeout(wakeTimer);
      wakeTimer = null;
    }
  };

  /**
   * 消费方数据还没到：按固定节奏补几次，不占用 30s 的常规周期。
   *
   * 每次仍过 `canFetch()`：期间若收盘，立即停（不能拿「重试」当绕过闸门的理由）。
   */
  const scheduleEmptyRetry = () => {
    if (emptyRetryAttempt >= EMPTY_HOLDINGS_RETRY_DELAYS_MS.length) return;
    const delay = EMPTY_HOLDINGS_RETRY_DELAYS_MS[emptyRetryAttempt];
    emptyRetryAttempt += 1;
    emptyRetryTimer = window.setTimeout(async () => {
      emptyRetryTimer = null;
      if (!(await canFetch())) {
        status.value = "closed";
        return;
      }
      if (!(await fetchAndUpdate())) scheduleEmptyRetry();
    }, delay);
  };

  /**
   * 开盘前打开页面：安排一次到点唤醒。
   *
   * 旧实现在 `canFetch()` 为 false 时直接 `return`，既不轮询也不重试——9:00 打开
   * 首页一直挂着，整个上午的数据都停在进页面那一刻（#2885）。
   * 只对**交易日**安排：非交易日当天不会再开市；交易日历失败也不安排
   * （与 `canFetch` 同一条保守纪律，宁可少抓一轮也不空跑）。
   */
  const scheduleWakeAtOpen = async (token: number) => {
    if (!(await isTradingDay())) return;
    // 查日历期间可能已 stop() / 失活：本轮作废，不能再装定时器
    if (token !== startToken) return;
    const delay = msUntilTradingOpen(new Date());
    if (delay === null || delay <= 0) return;
    wakeTimer = window.setTimeout(() => {
      wakeTimer = null;
      void start();
    }, delay);
  };

  /**
   * 盘后收盘快照（自选页「当日盈亏」真实值）：交易日 15:00 后取一次已确认价
   * （股票收盘价 / 基金官方净值），注入 `items` 供列展示，但**保持 `status="closed"`**、
   * 不轮询、不点亮交易态（否则会错误触发盘中分时重拉、刷新控件解除置灰）。
   *
   * 入口约束：`start()` 在 `canFetch()` 为 false（休市/收盘）的分支里调用本函数，
   * 故此处只需再判「是否真的盘后」与「当天是否已取过」——交易日历与时段闸门已由上游承担。
   * 取数走与正常轮询同一份 `calculateHoldingsValuation`，确认态由 `quoteStatus` 按
   * 数据源自带日期/时刻判定（股票 15:00 后 = 收盘价、基金 NAV/jzrq=今天 = 已公布净值）。
   */
  const fetchClosingSnapshot = async (token: number) => {
    if (!options?.fetchClosingSnapshot) return;
    const today = localDateStr(new Date());
    if (closingSnapshotFetchedFor === today) return; // 当天只取一次
    if (!(await isTradingDay())) return;
    if (!isAfterTradingClose(new Date())) return; // 仅盘后；开盘前不取（上一交易日数据同源）
    const holdings = getHoldings();
    // ⚠️ 标记必须落在「真的取到数」之后：页面 setup 时列表还没回来，holdings 是空数组。
    // 旧写法先写 closingSnapshotFetchedFor = today 再判空 → 空集合提前 return，
    // 当天再也不会重试 ⇒ 盘后「当日盈亏」整列永远 `—`（用户 2026-12-21 23:00 实测）。
    if (holdings.length === 0) return;
    closingSnapshotFetchedFor = today;
    const result = await calculateHoldingsValuation(holdings, getStaticPrice);
    if (token !== startToken) return; // 期间已 stop()/失活：丢弃过期结果
    items.value = result.items;
    summary.value = result.summary;
    if (result.summary?.updateTime) {
      lastUpdateTime.value = result.summary.updateTime;
    }
    status.value = "closed"; // 显式保持：盘后快照不点亮交易态
  };

  // ✅ 核心修复 2：start 中自动休市时，只影响 status，绝对不改变 enabled 的物理状态
  const start = async () => {
    const token = ++startToken;
    stopPolling();
    clearWakeTimer();
    clearEmptyRetry();
    emptyRetryAttempt = 0;

    // #2338：先判能否取数，不能则直接返回（不启动轮询、不改 enabled）
    if (!(await canFetch())) {
      if (token !== startToken) return;
      status.value = "closed";
      // #2885：开盘前打开页面时必须安排到点唤醒，否则整个上午都不刷新
      void scheduleWakeAtOpen(token);
      // 盘后收盘快照：交易日 15:00 后取一次已确认价（收盘价 / 官方净值），
      // 供「当日盈亏」列展示真实值；仍保持 status="closed"，不轮询、不点亮交易态。
      if (options?.fetchClosingSnapshot) void fetchClosingSnapshot(token);
      return;
    }

    const filled = await fetchAndUpdate();
    // 取数期间可能已经 stop() / 失活：不再起轮询
    if (token !== startToken) return;
    schedulePolling();
    // #2885：holdings 依赖消费方的首个接口，此时可能还是空集合
    if (!filled) scheduleEmptyRetry();
  };

  // ✅ 用户主动关闭实时估值时：停止轮询并清空数据（此后表格回退到后端静态 current_price）
  const stop = () => {
    startToken += 1;
    stopPolling();
    clearEmptyRetry();
    clearWakeTimer();
    emptyRetryAttempt = 0;
    // 重置收盘快照日期标记：重新开启时允许在新交易日重新取一次
    closingSnapshotFetchedFor = null;
    status.value = "idle";
    items.value = [];
    summary.value = null;
    lastUpdateTime.value = "";
  };

  const manualRefresh = async () => {
    if (!enabled.value) return;
    // #2338：手动刷新也要受休市闸门管制，避免休市日手动点击仍发请求
    if (!(await canFetch())) {
      status.value = "closed";
      // 盘后重试收盘快照（2026-12-21）：`start()` 在页面 setup 时跑，
      // 那一刻消费方的列表还没回来（holdings 为空）⇒ 快照那次取不到数。
      // 列表到位后这条路径会再调一次 manualRefresh，这里补一次机会，
      // 否则「当日盈亏」整列要等用户手动再进一次页面才有值。
      if (options?.fetchClosingSnapshot) void fetchClosingSnapshot(startToken);
      return;
    }
    await fetchAndUpdate();
  };

  if (enabled.value) {
    start();
  }

  // 平台级总闸异步拉取：返回后若平台关闭，强制停轮询并置 enabled=false，
  // 使前端（含匿名探市页）尊重后端一键关闭（改 env 即可、无需发版）。
  // enabled 初始值仍取 localStorage 用户级偏好，待总闸确认后再覆盖。
  void fetchPlatformEnabled().then(platformOn => {
    if (!platformOn && enabled.value) {
      stop();
      enabled.value = false;
    }
  });

  onBeforeUnmount(() => {
    startToken += 1;
    stopPolling();
    clearEmptyRetry();
    clearWakeTimer();
  });

  /**
   * keep-alive 的激活 / 失活（#1104 公共层，此前缺失）：
   * `/watchlist`、`/panorama`、`/dividends` 都是 `keepAlive: true`
   * （`router/modules/home.ts`），切走时组件**不卸载**——`onBeforeUnmount` 根本不触发，
   * 于是定时器继续按 30s 一次打行情接口，而此时新页面自己的实例也在轮询，等于双份。
   * 消费者每多一处（#1104 把持仓双线接进账户详情 / 组合 / 策略后）这个放大就越明显。
   *
   * - 失活：只停定时器，**不清空已取到的行情**（`stop()` 会清空）——用户切回来时
   *   表格里仍是刚才那份估值，不会先闪一下空值再补上。
   * - 激活：走 `start()` 而不是裸启定时器——离开期间可能已收盘、刷新档位也可能
   *   在别的页面被改过，`start()` 会按当前状态重新判定。
   *
   * 非 keep-alive 组件上这两个钩子不会被调用，注册无副作用（`/inventory` 即此类）。
   */
  onDeactivated(() => {
    deactivated = true;
    startToken += 1;
    stopPolling();
    // 失活页不在后台取数，也不该在后台被唤醒（切回来时 onActivated 会重新 start）
    clearEmptyRetry();
    clearWakeTimer();
    emptyRetryAttempt = 0;
  });

  onActivated(() => {
    // 首次挂载：setup 里已 start()，此处只消费标记不再重复取数
    if (!deactivated) return;
    deactivated = false;
    if (enabled.value) void start();
  });

  return {
    enabled,
    toggle,
    status,
    items,
    summary,
    lastUpdateTime,
    refreshInterval,
    setRefreshInterval,
    manualRefresh
  };
}
