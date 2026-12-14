# -*- coding: utf-8 -*-
"""akshare 适配器 —— 核心 Mixin（身份 / 熔断器 / 共用助手）。

本包按**数据域**拆分 ``AkshareAdapter``（拆分前单文件 2024 行、一个 1826 行大类）：
``price`` 行情与证券名录、``fund`` 基金档案/评级/持仓、``index`` 指数名录与估值、
``corporate_action`` 分红送转配股、``convertible_bond`` 可转债。域之间只通过
``self`` 调方法；共享状态（``_em_kline_breaker`` / 基金经理缓存）留在本模块。

模块级常量与 helper（报告期解析、行业体系判定、评级列契约、规模列契约）也都在这里：
它们被多个域共用，并被测试与 ``contract.py`` 当作契约快照直接引用。
"""

import math
import re
from datetime import date, datetime
from typing import Optional

from loguru import logger

# 基金经理全量接口（东财 fund_manager_em）偶发抖动，首次拉取的有限重试策略
_FUND_MANAGER_RETRY = 3
_FUND_MANAGER_RETRY_SLEEP = 3  # 秒

# 日线取数中**不接受日期区间参数**的品类：可转债（bond_zh_hs_cov_daily）与 ETF 的
# 新浪保底源（fund_etf_hist_sina）都会返回全部历史，必须由调用侧本地裁剪（#1104）。
# ETF 主源（腾讯 stock_zh_a_hist_tx）与备源（东财）虽接受日期参数，但保底路径不接受，
# 故 etf 保留在名单里统一裁剪（对接受参数的源只是二次裁剪，无副作用）
_NO_WINDOW_SEC_TYPES = ('bond', 'etf')

# ── 东财 K 线连接级失败熔断器 ────────────────────────────────────────────────
# WHY：2026-10-14 实测 push2his.eastmoney.com 对本机 IP 级拒绝（RemoteDisconnected，
# curl 直连同样失败）。东财挂掉期间每只 ETF 仍白烧 adjust='' 与 adjust='qfq' 两轮、
# 每轮 urllib3 重试 3 次（约 7~10 秒/只）才走到既有回退，8 只持仓 ETF 一轮多耗
# 约 1.5 分钟并刷屏 WARNING（当日实测 16 条）。
# 自 2026-10-14 起东财已降为 ETF 日线**备源**（主源切腾讯，见 _fetch_etf_frame），
# 仅在腾讯失败时才会被尝试；熔断语义不变：
# 连续 2 次连接级失败后 600s 内跳过东财——adjust='' 直切新浪保底、
# adjust='qfq' 直接返回 None（adj_close 由 _fetch_adj_close_map 回退 close）；
# 一次成功即复位；冷却过期后下一次调用即半开试探。仅连接级异常（ConnectionError /
# Timeout）计数，解析错等业务异常不计。数据自愈仍靠 price_history 缺口回补下次运行。
_EM_KLINE_FAILURE_THRESHOLD = 2
_EM_KLINE_BREAKER_COOLDOWN = 600  # 秒


class _EmKlineBreaker:
    """东财 K 线连接级失败熔断器（进程内共享，见模块级常量处的 WHY 说明）。"""

    def __init__(self):
        self._consecutive = 0
        self._open_until = 0.0

    def should_skip(self, now: float) -> bool:
        """熔断是否处于打开期（now 早于冷却截止时间）。"""
        return now < self._open_until

    def record_success(self) -> None:
        """一次成功即完全复位（含关闭熔断）。"""
        self._consecutive = 0
        self._open_until = 0.0

    def record_connection_failure(self, now: float) -> None:
        """记录一次连接级失败；达到阈值时打开熔断并打日志。"""
        self._consecutive += 1
        if self._consecutive >= _EM_KLINE_FAILURE_THRESHOLD:
            self._open_until = now + _EM_KLINE_BREAKER_COOLDOWN
            logger.info(
                f'东财 K 线连接级失败连续 {self._consecutive} 次，熔断打开 '
                f'{_EM_KLINE_BREAKER_COOLDOWN}s：期间 ETF 未复权直切新浪回退、'
                '复权请求直接跳过（adj_close 回退 close）'
            )

    def reset(self) -> None:
        """测试用：清零计数并关闭熔断。"""
        self._consecutive = 0
        self._open_until = 0.0


_em_kline_breaker = _EmKlineBreaker()

# ── 基金持仓明细 / 行业配置（#870）─────────────────────────────────────────────
# 东财基金档案-投资组合有两个端点，取数语义都是「**报告年份**」，不是日期：
#   · 持仓明细：fundf10.eastmoney.com/FundArchivesDatas.aspx?type=jjcc（HTML 片段）
#   · 行业配置：api.fund.eastmoney.com/f10/HYPZ/（``callback({...})`` 包裹的标准 JSON）
# 两者的 year 默认值在上游分别是硬编码的 "2024" / "2023"（长期未更新），**必须显式传当年**，
# 否则静默拿到两年前的旧数据（本仓实测：不传参 → 返回全为 2024 年四个季度）。
_EM_HYPZ_URL = 'https://api.fund.eastmoney.com/f10/HYPZ/'

# 行业分类体系。东财同一端点**混用两套体系且不做任何标记**：
#   · 证监会门类：单字母 A~S（境内股票）
#   · GICS 板块：两位数字 10/15/20/…（港股等）
# 两套体系语义不重叠（GICS 的「非必需消费品」在证监会门类里并入「制造业」），
# **不可合并聚合**，必须分区存储与分区展示。判定靠代码形态而非名称字符串猜测。
_HY_SCHEME_CSRC = 'csrc'
_HY_SCHEME_GICS = 'gics'
_HY_SCHEME_UNKNOWN = 'unknown'

# 披露口径：季报（Q1/Q3）只披露前十大；半年报/年报（Q2/Q4）披露全量（东财服务端上限 100 条）
_BASIS_TOP10 = 'top10'
_BASIS_FULL = 'full'

_QUARTER_END_MONTH_DAY = {1: '-03-31', 2: '-06-30', 3: '-09-30', 4: '-12-31'}
# 实测季度标签形如 '2026年2季度股票投资明细'（前后还有基金简称、来源、截止日等噪声）
_REPORT_PERIOD_RE = re.compile(r'(\d{4})\s*年\s*(\d)\s*季度')


def _to_float(value) -> float:
    """宽松转 float：容忍东财字段里的 ``%``、千分位与 NaN（NaN 归 0，避免污染数值列）。"""
    try:
        num = float(str(value).replace('%', '').replace(',', '').strip())
    except (TypeError, ValueError):
        return 0.0
    return 0.0 if math.isnan(num) else num


def parse_report_period(label) -> Optional[tuple]:
    """从东财季度标签解析 ``(year, quarter)``；解析不出返回 ``None``（调用方丢弃该行）。"""
    match = _REPORT_PERIOD_RE.search(str(label or ''))
    if not match:
        return None
    year, quarter = int(match.group(1)), int(match.group(2))
    return (year, quarter) if 1 <= quarter <= 4 else None


def format_report_period(period: tuple) -> str:
    """``(2026, 2)`` → ``'2026Q2'``（报告期即版本键）。"""
    return f'{period[0]}Q{period[1]}'


def report_period_date(period: tuple) -> date:
    """``(2026, 2)`` → ``date(2026, 6, 30)``（报告期截止日）。"""
    return date.fromisoformat(f'{period[0]}{_QUARTER_END_MONTH_DAY[period[1]]}')


def holding_basis_of(quarter: int) -> str:
    """报告期 → 披露口径：Q2/Q4 全量，Q1/Q3 仅前十大。"""
    return _BASIS_FULL if quarter in (2, 4) else _BASIS_TOP10


def industry_scheme_of(industry_code) -> str:
    """行业代码 → 分类体系（单字母 A~S = 证监会门类；纯数字 = GICS 板块）。"""
    code = str(industry_code or '').strip().upper()
    if len(code) == 1 and 'A' <= code <= 'S':
        return _HY_SCHEME_CSRC
    if code.isdigit():
        return _HY_SCHEME_GICS
    return _HY_SCHEME_UNKNOWN


# ── 晨星星级评级（#1440） ──────────────────────────────────────────────
# 东财评级总汇页：akshare `fund_rating_all()` 的同源端点。**不走 akshare 的解析**——
# 其内部是 `split("var")[6]` + 27 列按序号硬映射，上游改版时要么字段数对不上
# 响亮报错、要么**数量不变仅换序 → 静默错位**（把招商证券的值当晨星落库），
# 黑箱漂移时我们无感知（实证见 docs/dev/fund-rating-collection.md §1.3）。
_EM_FUND_RATING_URL = 'https://fund.eastmoney.com/data/fundrating.html'

# `var fundinfos` 字段位置契约（0-based；2026-10-24 实测 + 三重坐实）：
#   ① 三家机构专页反证链 100% 命中：招商 pos10 15576/15576、上海 pos12 382/382、
#      济安 pos16 46/46（akshare fund_rating_zs/_sh/_ja 同源专页回查综合页）；
#   ② 晨星官方 MCP `getFundPerformance.starRatingDetails` 标注 ratingPeriod=36，
#      探针 000001/110011/161725 的 3 年期评级与 pos14 逐只一致；
#   ③ pos7「5星评级家数」== 四家 5 星列计数之和，18568/18568 自洽。
# 位置即契约——调整任何一行前先重跑反证链与 MCP 对账。
_FR_CODE, _FR_NAME, _FR_TYPE = 0, 1, 2
_FR_STAR_COUNT = 7  # 5星评级家数（仅统计下面四家）
_FR_ZS, _FR_SH, _FR_MS, _FR_JA = 10, 12, 14, 16  # 招商 / 上海 / 晨星 / 济安（均 3 年期）
_FR_MS_DELTA = 15  # 晨星较上期（实测 -4~+3；000001=-1 与晨星官方历史 2026-06→09 降星吻合）
_FR_FIELDS = 27
# 存在性探针：用**存在性**而非固定星级值——评级月度会变，固定值会误报。
# 三只覆盖混合 / QDII / 行业指数三种类型，且均与晨星官方 MCP 对过账。
_FR_PROBES = ('000001', '110011', '161725')
# 规模下限（无历史存储时的「分布漂移」等价物）：低于经验值即 WARNING 人工复核
_FR_MIN_RECORDS = 10000
_FR_MIN_RATED = 5000


class AkshareCoreMixin:
    """适配器核心：身份、上游熔断器与跨域共用的取值/转换助手。"""

    def __init__(self):
        self._fund_manager_cache = None
        # 是否已发起过全量拉取（注意：不能用 hasattr(_fund_manager_cache) 判定，
        # 该属性在 __init__ 即存在，会导致「首次拉取」分支永不执行、经理同步恒空转）
        self._fund_manager_fetched = False
        self.logger = logger.bind(adapter='akshare')

    def get_name(self) -> str:
        return 'akshare'

    def get_version(self) -> str:
        from app.core.akshare_lazy import get_akshare

        ak = get_akshare()
        return getattr(ak, '__version__', 'unknown')

    @staticmethod
    def _to_date(value) -> Optional[date]:
        """宽松转 date：兼容 datetime / date / 'YYYY-MM-DD' / 'YYYYMMDD'。"""
        if value is None:
            return None
        if isinstance(value, datetime):  # datetime 是 date 的子类，须先判
            return value.date()
        if isinstance(value, date):
            return value
        s = str(value).strip()
        if not s:
            return None
        for fmt in ('%Y-%m-%d', '%Y%m%d'):
            try:
                return datetime.strptime(s[:10], fmt).date()
            except ValueError:
                continue
        return None

    @staticmethod
    def _opt_float(row, key: str) -> Optional[float]:
        """安全取 float：缺失 / NaN / 非数字一律 None（不返回 0，避免「没数据」被读成「真的是 0」）。

        `fund_manager_em` 这三列存在空值与 ``'--'`` 占位，故必须逐值判定，
        不能依赖 pandas 的 ``pd.to_numeric`` 批量转换后统一判断。
        """
        try:
            raw = row.get(key)
        except Exception:  # noqa: BLE001
            return None
        if raw is None:
            return None
        text = str(raw).strip()
        if not text or text in {'--', '-', 'nan', 'None'}:
            return None
        try:
            value = float(text)
        except (TypeError, ValueError):
            return None
        # NaN 自身（float('nan')）比较恒 False，须显式判定
        return None if value != value else value

    @staticmethod
    def _to_ratio(value):
        try:
            return float(value)
        except (TypeError, ValueError):
            return 0.0

    @staticmethod
    def _pick_col(df, keywords: tuple) -> str:
        """按子串匹配 DataFrame 列名（防 akshare 版本间列名漂移 + 控制台 mojibake 误判）。"""
        for c in df.columns:
            if any(k in str(c) for k in keywords):
                return c
        raise KeyError(f'未找到含 {keywords} 的列，实际列: {list(df.columns)}')

    # ── 可转债条款（#1285 消费侧 / #1393） ──

    @staticmethod
    def _num(value) -> Optional[float]:
        """宽松转 float，缺失/不可解析返回 None（区别于 _to_ratio 的 0.0 兜底）。"""
        if value is None:
            return None
        s = str(value).strip()
        if s in ('', 'nan', 'None', '--', '-'):
            return None
        try:
            return float(s)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _int(value) -> Optional[int]:
        """宽松转 int（强赎天计数等），缺失返回 None。"""
        f = AkshareCoreMixin._num(value)
        return int(f) if f is not None else None

    @staticmethod
    def _cell(row, *keys):
        """按候选列名宽松取值（防 akshare 版本间列名漂移）；全缺返回 None。"""
        for k in keys:
            if k in row.index:
                v = row[k]
                if v is not None and str(v).strip() not in ('', 'nan', 'None', '--'):
                    return v
        return None
