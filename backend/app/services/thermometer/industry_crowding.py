# -*- coding: utf-8 -*-
"""
行业拥挤度（"韭菜投资学"方法）· v2 接入版 · 三维并列
====================================================
原理： 拥挤度 = 各行业 PB 相对 A 股整体 PB 的倍数，在历史(2010-06起)中的百分位。
       倍数 = 行业PB / 全A中位PB；分位越低=相对A股越便宜(适合埋伏)，越高=越热门。

三维口径（均以历史百分位呈现，见 issue #892）：
  1. PB 倍数百分位（估值视角，现有）：行业PB / 全A中位PB 的历史百分位。
  2. 成交额占比百分位（资金热度）：行业成交额 / 全A成交额占比的历史百分位。
  3. 换手率百分位（资金热度）：行业换手率的历史百分位。

 数据源：
 · **外部临时源（默认关闭，需显式开启）**：fundfof.com 公开接口，提供 31 个申万一级行业的
   综合拥挤度 / 成交额占比 / 换手率 / 60 日线上占比 / 60 日新高占比 / 融资买入占比 / 百万大单
   （均为百分位口径）。这是**过渡方案**：该接口未授权、随时可能失效，仅个人自用验证；
   **2026-12-07 起默认关闭**（#1502 止血，本仓是 public 仓库，未授权源不该默认在生产跑），
   需显式置 `FUNDFOF_CROWDING_ENABLED=1` 才启用，置 0/未设/空串均走以下原三路径。
   见 `fundfof_crowding.py` 头注释。

 · PB 维度（默认 legulegu 免费，无需 token）：覆盖部分申万行业（消费/医药/金融/信息…）。
     · 分母(全A中位PB)：优先 ak.stock_a_all_pb()（legulegu，2005+全历史，免费无 token）。
     · 分子(行业PB)：legulegu index-basic-pb（免费，需 token，由 akshare 内置 JS 生成）。
     · 分母兜底链：legulegu 不可用 → 本地缓存 → baostock 批量当日全A中位PB → 东财实时 → 全失败整组标灰。
     · 分子全覆盖路径（可选，预留）：baostock(申万一级全行业)/tushare(申万一级31行业)，
       需本机直连 baostock 或 TUSHARE_TOKEN，沙箱网络不可达故默认不走。
  · 成交额占比维度（**中证指数官网，非东财**，#1431）：行业指数与分母(中证全指 000985)
    的成交金额均取自 csindex（akshare `stock_zh_index_hist_csindex`），与 PB 维度的中证行业口径一致。
    来源：legulegu 的 sw-congestion / sw-amount-ratio 为 VIP 接口（免费 token 返回 {"vip": false}），
    故改用中证官网（不提供换手率）。
  · 换手率维度（东财 push2his K线接口，**降级为兜底**）：中证官网无换手率，故仍走东财行业指数
    历史（2011-08 起，15 年，满足分位窗口）；东财受突发配额限流，故配长退避（见下）。

 请求规范（东财 WAF 敏感，防封禁，见 core/requests_patch.py 文件头）：
  · 本地缓存优先（`CACHE_FILE_DIR` 下的 em_industry_hist/，运行时缓存不入库）：缓存新鲜直接复用，0 请求；
  · 缓存过期只拉增量（beg=缓存最新日期），不重复全量拉取；
  · 请求间隔克制：行业循环 1.5s，请求前 1.0s，失败退避 8s 后最多重试 1 次（#1431 拉长）；
  · 完整浏览器请求头伪装（UA/Referer/Accept/Accept-Language）。
  教训：连续 9 次全量请求会触发东财 IP 级 RemoteDisconnected 封禁（限流窗口 5+ 分钟），
        请求必须克制、伪装、带缓存，绝不能一上来就打流量。成交额维度已迁走，东财仅剩换手率一处。

健壮性：所有网络调用均 try/except + timeout，失败整组返回 stale 占位；
        两维失败仅对应字段为 None 并在 note 标注，绝不抛异常阻塞
        TemperatureJob 主链路（与 README 降级设计一致）。

接入方式（供 TemperatureJob 调用）：
    from app.services.thermometer.industry_crowding import fetch_industry_crowding
    records = fetch_industry_crowding()   # List[dict], 扁平 multi 格式，可直接 save_multi_items
"""

import datetime
import json
import os
import re
import time
from typing import List, Optional

from loguru import logger

from app.core.cache import resolve_cache_subdir

try:
    import pandas as pd
    import requests

    HAS_AK = True
except Exception as e:  # noqa
    HAS_AK = False
    logger.warning(f'行业拥挤度依赖缺失(akshare/pandas/requests)，将整组标灰: {e}')

try:
    from app.core.time_utils import now_shanghai
except Exception:  # noqa

    def now_shanghai():
        return datetime.datetime.now()


try:
    from app.services.thermometer.fundfof_crowding import fetch_fundfof_crowding
except Exception as e:  # noqa: BLE001
    logger.warning(f'外部临时源(fundfof)导入失败，将回落原路径: {e}')

    def fetch_fundfof_crowding():
        """导入失败兜底：视为不可用（不阻塞主链路）。"""
        return []


HERE = os.path.dirname(os.path.abspath(__file__))
ALLPB_CACHE = os.path.join(
    HERE, 'data', 'all_pb.csv'
)  # 全A中位PB历史基线(跨源复用分母)；是基线数据非运行时缓存，禁止删除(见 data/README.md)


def baostock_cache_dir() -> str:
    """baostock 路径的本地 PB 缓存目录（#1539）。

    原先硬编码为 `HERE/cache/baostock_pb`（**源码树内**），不认 env `CACHE_FILE_DIR`：
    按环境指定缓存目录（容器 / 只读文件系统 / CI）时只生效一半。现经
    `resolve_cache_subdir()` 与其它缓存同源。

    ⚠️ **必须调用期解析**，不要退回模块级常量——常量在 import 那一刻就绑定了环境，
    之后再设 `CACHE_FILE_DIR` 完全无效（#1531 / #1537 / #1539 同一个坑，已连犯三次）。
    """
    return str(resolve_cache_subdir('baostock_pb'))


UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'


def _log(*a):
    """诊断信息走 logger（原为 stderr，避免污染聚合器 stdout）。"""
    logger.debug(' '.join(str(x) for x in a))


# 申万一级行业（用于 tushare / 展示）
# 2026-09-14（#1431 决策 D）：对齐申万现行 31 个——剔除 2021 版已拆分的过时条目
# 801020「采掘」（拆为 801950 煤炭 / 801960 石油石化），补入 801970 环保 / 801980 美容护理。
# 权威口径：akshare `sw_index_first_info()`（申万官网），数量以 sw_industry_source.EXPECTED_INDUSTRY_COUNT 为准。
SW_INDUSTRY = {
    '农林牧渔': '801010.SH',
    '化工': '801030.SH',
    '钢铁': '801040.SH',
    '有色金属': '801050.SH',
    '电子': '801080.SH',
    '家用电器': '801110.SH',
    '食品饮料': '801120.SH',
    '纺织服装': '801130.SH',
    '轻工制造': '801140.SH',
    '医药生物': '801150.SH',
    '公用事业': '801160.SH',
    '交通运输': '801170.SH',
    '房地产': '801180.SH',
    '商业贸易': '801200.SH',
    '休闲服务': '801210.SH',
    '综合': '801230.SH',
    '建筑材料': '801710.SH',
    '建筑装饰': '801720.SH',
    '电气设备': '801730.SH',
    '国防军工': '801740.SH',
    '计算机': '801750.SH',
    '传媒': '801760.SH',
    '通信': '801770.SH',
    '银行': '801780.SH',
    '非银金融': '801790.SH',
    '汽车': '801880.SH',
    '机械设备': '801890.SH',
    '煤炭': '801950.SH',
    '石油石化': '801960.SH',
    '环保': '801970.SH',
    '美容护理': '801980.SH',
}
# legulegu 免费路径：实测可用的行业指数（覆盖不均，但方法完整可跑）
LEGULEGU_INDUSTRY = {
    '中证消费': '000990.SH',
    '中证医药': '000991.SH',
    '中证金融': '000992.SH',
    '中证信息': '000993.SH',
    '中证白酒': '399997.SZ',
    '中证煤炭': '399998.SZ',
    '中证主要消费': '000932.SH',
    '中证金融地产': '000934.SH',
}


# ───────────────── 市场整体 PB（分母，三路径共用）─────────────────
def _save_allpb_cache(s: pd.Series):
    """把全A中位PB序列(按日期索引)落盘缓存，供后续复用 / 限流时回退。

    防护：data/all_pb.csv 是受保护的历史基线（见 data/README.md，禁止删除/清理）。
    若磁盘已存在明显更长的历史文件（>1000 行且新序列不足其一半），视为降级/污染，
    拒绝用短序列覆盖，避免误删基线（例如兜底分支只产出一个当日点、或测试误写）。
    仅在基线文件缺失/为空时才允许新建。
    """
    try:
        if os.path.exists(ALLPB_CACHE):
            existing_rows = 0
            try:
                with open(ALLPB_CACHE, encoding='utf-8') as _f:
                    existing_rows = max(existing_rows, sum(1 for _ in _f) - 1)
            except Exception:  # noqa
                existing_rows = 0
            if existing_rows > 1000 and len(s) < existing_rows / 2:
                logger.warning(
                    f'[分母] 拒绝覆盖 all_pb.csv：新序列 {len(s)} 行 < 现有 {existing_rows} 行，'
                    f'疑似降级或污染，跳过写入以保留基线'
                )
                return
        os.makedirs(os.path.dirname(ALLPB_CACHE), exist_ok=True)
        s.index.name = 'date'
        s.rename('middlePB').to_frame().to_csv(ALLPB_CACHE)
    except Exception as e:  # noqa
        _log('  [warn] 缓存全A PB 失败:', str(e)[:60])


def _load_allpb_cache():
    if not os.path.exists(ALLPB_CACHE):
        return None
    try:
        df = pd.read_csv(ALLPB_CACHE, parse_dates=['date']).dropna()
        return df.set_index('date')['middlePB']
    except Exception:
        return None


def _baostock_market_median_pb():
    """兜底：用 baostock 批量取某日全 A 股 pbMRQ 的中位数（当日分位点）。

    走 `query_daily_history_k_AStock(date)` 单次批量接口（含 pbMRQ 字段），
    一次网络往返即得全市场中位 PB，无需逐股遍历。
    仅在 legulegu 不可达且无本地缓存时触发，作为东财的替代兜底。

    baostock 底层为无超时的阻塞 socket，服务器不可达时会无限挂起，
    因此在线程内执行并施加超时，超时/异常一律返回 None（进入下一级兜底）。
    """
    import statistics as _st

    try:
        from concurrent.futures import ThreadPoolExecutor
        from concurrent.futures import TimeoutError as _FutureTimeout

        def _run():
            import baostock as bs

            bs.login()
            try:
                rs = bs.query_daily_history_k_AStock(date=datetime.date.today().isoformat())
                rows = []
                while rs.next():
                    d = rs.get_row_data()
                    # 字段通常含 date,code,...,pbMRQ；逐列名定位 pbMRQ 更稳
                    try:
                        fields = rs.fields
                        idx = fields.index('pbMRQ')
                        v = float(d[idx])
                        if v > 0:
                            rows.append(v)
                    except (ValueError, TypeError, IndexError):
                        continue
                return float(_st.median(rows)) if rows else None
            finally:
                try:
                    bs.logout()
                except Exception:
                    pass

        with ThreadPoolExecutor(max_workers=1) as ex:
            fut = ex.submit(_run)
            return fut.result(timeout=20)
    except (_FutureTimeout, Exception) as e:  # noqa: BLE001 - 任一失败都降级
        _log('  [warn] baostock 分母兜底失败:', str(e)[:60])
        return None


def _eastmoney_current_median_pb():
    """兜底：用东财 push2 全A 实时 PB(f23) 算【当前】中位PB（无历史）。
    仅在 legulegu 不可用且本地无缓存时调用，作为当日分母的最新点。"""
    try:
        import statistics as _st

        r = requests.get(
            'https://push2.eastmoney.com/api/qt/clist/get',
            params={'pn': 1, 'pz': 5000, 'fs': 'm:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23', 'fields': 'f12,f14,f23'},
            headers={'User-Agent': UA, 'Referer': 'https://quote.eastmoney.com/'},
            timeout=8,
        )
        rows = (r.json().get('data') or {}).get('diff') or {}
        pbs = []
        for v in rows.values():
            try:
                x = float(v.get('f23'))
                if x > 0:
                    pbs.append(x)
            except Exception:
                pass
        if not pbs:
            return None
        return float(_st.median(pbs))
    except Exception as e:  # noqa
        _log('  [warn] 东财实时PB兜底失败:', str(e)[:60])
        return None


def market_pb_series():
    """
    全A中位PB（行业拥挤度的分母），返回 (Series|None, meta)。
      meta = {'src': 'legulegu'|'cache'|'baostock'|'eastmoney-live'|'unavailable',
              'hist_ok': bool   # True=有2010+历史(可算百分位); False=仅当日点}
    健壮策略：
      1) 优先 ak.stock_a_all_pb()（legulegu，2005+全历史）→ 成功即落盘缓存。
      2) legulegu 限流/宕机 → 读本地缓存（上次成功的历史）。
      3) 既无限流恢复也无缓存 → baostock 批量取当日全 A 中位 PB（替代已封的东财兜底），
         追加进缓存，之后每天跑都补一个点，历史会随时间自增长（hist_ok=False，分位暂不可用）。
      4) baostock 也不可达 → 东财实时PB（历史遗留兜底，目前出口 IP 被封，实际不可用）。
      5) 全失败 → 返回 (None, unavailable)，由上层优雅标灰，绝不抛异常阻塞主链路。
    """
    # 1) legulegu 全历史
    try:
        from app.core.akshare_lazy import get_akshare

        ak = get_akshare()

        df = ak.stock_a_all_pb()[['date', 'middlePB']].copy()
        df['date'] = pd.to_datetime(df['date'])
        s = df.dropna().set_index('date')['middlePB']
        if not s.empty:
            _save_allpb_cache(s)
            _log(f'  [分母] legulegu 全A中位PB 成功，{len(s)} 个交易日，最新={s.iloc[-1]:.2f}')
            return s, {'src': 'legulegu', 'hist_ok': True}
    except Exception as e:  # noqa
        _log('  [分母] legulegu(stock_a_all_pb) 暂不可用:', str(e)[:70])

    # 2) 本地缓存（上次成功的历史）
    cached = _load_allpb_cache()
    if cached is not None and not cached.empty:
        _log(f'  [分母] 复用本地缓存全A中位PB，{len(cached)} 个交易日，最新={cached.iloc[-1]:.2f}')
        return cached, {'src': 'cache', 'hist_ok': True}

    # 3) baostock 实时兜底（仅当日点，替代已封的东财）
    cur = _baostock_market_median_pb()
    src_prefix = 'baostock'
    if cur is None:
        # 3b) baostock 不可达 → 东财实时PB（历史遗留兜底，目前出口 IP 被封，实际不可用）
        cur = _eastmoney_current_median_pb()
        src_prefix = 'eastmoney-live'
    if cur is not None:
        s = pd.Series({pd.Timestamp.today().normalize(): round(cur, 3)})
        _save_allpb_cache(s)
        _log(f'  [分母] {src_prefix}中位PB={cur:.2f}（仅当日点，分位待历史积累）')
        return s, {'src': src_prefix, 'hist_ok': False}

    # 4) 全失败
    _log('  [分母] 全A中位PB 所有来源均不可用')
    return None, {'src': 'unavailable', 'hist_ok': False}


# ───────────────── 路径A：legulegu（免费，部分行业）─────────────────
def _legulegu_token():
    from py_mini_racer import MiniRacer

    from app.core.akshare_lazy import get_akshare

    ak = get_akshare()

    akdir = os.path.dirname(ak.__file__)
    txt = open(akdir + '/stock_feature/stock_a_pe_and_pb.py', encoding='utf-8', errors='ignore').read()
    hash_code = re.search(r'hash_code\s*=\s*"""(.*?)"""', txt, re.S).group(1)
    js = MiniRacer()
    js.eval(hash_code)
    return js.call('hex', datetime.date.today().isoformat()).lower()


def industry_pb_legulegu(code):
    from akshare.stock_feature.stock_a_pe_and_pb import get_cookie_csrf

    try:
        token = _legulegu_token()
        kw = get_cookie_csrf(url='https://legulegu.com/stockdata/sz50-ttm-lyr')
        r = requests.get(
            'https://legulegu.com/api/stockdata/index-basic-pb',
            params={'token': token, 'indexCode': code},
            **kw,
            timeout=10,
        )
        d = r.json().get('data') or []
        if not d:
            return None
        df = pd.DataFrame(d)
        df['date'] = (
            pd.to_datetime(df['date'], unit='ms', utc=True)
            .dt.tz_convert('Asia/Shanghai')
            .dt.tz_localize(None)
            .dt.normalize()
        )
        df = df.dropna(subset=['pb']).set_index('date')['pb']
        return df if not df.empty else None
    except Exception:
        return None


# ───────────────── 东财两维：成交额占比分位 + 换手率分位 ─────────────────
# legulegu 的 sw-congestion / sw-amount-ratio 为 VIP 接口（免费 token 拿不到数据），
# 改用东财 push2his K线接口拉行业指数历史（2011-08 起，15 年，满足分位窗口）。
#
# 请求规范（东财 WAF 敏感，防封禁，见 core/requests_patch.py 文件头）：
#   · 本地缓存优先（`CACHE_FILE_DIR` 下的 em_industry_hist/，运行时缓存不入库）：新鲜直接复用，0 请求；
#   · 缓存过期只拉增量（beg=缓存最新日期），不重复全量拉取；
#   · 请求间隔克制：行业循环 1.5s，请求前 0.5s，失败退避 2s 后最多重试 1 次；
#   · 完整浏览器请求头伪装（UA/Referer/Accept/Accept-Language）。
#   教训：连续 9 次全量请求会触发东财 IP 级 RemoteDisconnected 封禁（限流窗口 5+ 分钟），
#         请求必须克制、伪装、带缓存，绝不能一上来就打流量。


def em_hist_cache_dir() -> str:
    """东财行业指数历史缓存目录（#1539）。

    原先硬编码为 `HERE/cache/em_industry_hist`（源码树内），与 `baostock_cache_dir()`
    同因改造：经 `resolve_cache_subdir()` 解析，随 env `CACHE_FILE_DIR` 一起生效。
    同样**必须调用期解析**。
    """
    return str(resolve_cache_subdir('em_industry_hist'))


# 东财浏览器化请求头（与 requests_patch._EM_HEADERS 一致；requests_patch 会合并东财头，调用方头覆盖）
_EM_HEADERS = {
    'User-Agent': (
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
        '(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36'
    ),
    'Referer': 'https://quote.eastmoney.com/',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8',
    'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
}


def _em_secid(code: str) -> str:
    """中证指数代码 -> 东财 secid（沪市前缀 1，深市前缀 0）。"""
    base = code.split('.')[0]
    return ('1.' if code.endswith('.SH') else '0.') + base


def _em_cache_path(code: str) -> str:
    """东财历史缓存文件路径：code 中的点替换为下划线（如 000985_SH.parquet）。"""
    return os.path.join(em_hist_cache_dir(), code.replace('.', '_') + '.parquet')


def _em_cache_load(code: str) -> Optional[pd.DataFrame]:
    """读东财历史缓存（date 列 -> 索引）；优先 parquet，无引擎环境回退 CSV；缺失/损坏返回 None。"""
    try:
        path = _em_cache_path(code)
        if not os.path.exists(path):
            csv_path = path[: -len('.parquet')] + '.csv'
            if not os.path.exists(csv_path):
                return None
            path = csv_path
        df = pd.read_csv(path, parse_dates=['date']) if path.endswith('.csv') else pd.read_parquet(path)
        df['date'] = pd.to_datetime(df['date'])
        df = df.dropna(subset=['amount', 'turnover']).set_index('date').sort_index()
        return df if not df.empty else None
    except Exception as e:  # noqa
        _log(f'  [warn] 东财历史缓存读取失败({code}):', str(e)[:60])
        return None


def _em_cache_save(code: str, df: pd.DataFrame) -> None:
    """写东财历史缓存（date 列落盘）；优先 parquet，无引擎环境回退 CSV；失败仅记日志，绝不抛异常。"""
    try:
        os.makedirs(em_hist_cache_dir(), exist_ok=True)
        out = df.reset_index()
        out.columns = ['date', 'amount', 'turnover']
        path = _em_cache_path(code)
        try:
            out.to_parquet(path, index=False)
        except ImportError:
            # 环境无 pyarrow/fastparquet 时回退 CSV（读侧按扩展名自动识别）
            out.to_csv(path[: -len('.parquet')] + '.csv', index=False)
    except Exception as e:  # noqa
        _log(f'  [warn] 东财历史缓存写入失败({code}):', str(e)[:60])


def _recent_trading_day() -> datetime.date:
    """最近交易日：今天若非周末则为今天，否则上一个工作日（周五）。

    节假日无法精确判断，由 _em_cache_fresh 以「今天-3天」兜底放宽。
    """
    today = datetime.date.today()
    if today.weekday() < 5:
        return today
    return today - datetime.timedelta(days=today.weekday() - 4)


def _em_cache_fresh(cached: pd.DataFrame) -> bool:
    """缓存是否新鲜：最新日期 >= 最近交易日；节假日兜底放宽为 >= 今天-3天。"""
    last = cached.index[-1].date()
    if last >= _recent_trading_day():
        return True
    # 节假日（长假）无法精确判断最近交易日：缓存落在 3 天内视为新鲜，避免无谓请求
    return last >= datetime.date.today() - datetime.timedelta(days=3)


def _em_session() -> requests.Session:
    """东财专用会话：覆盖 requests_patch 挂的 total=3 自动重试适配器。

    requests_patch 会给所有 Session 挂重试适配器，失败时立刻重试 3 次，叠加多行业请求
    极易触发东财 IP 级封禁；此处用无重试适配器覆盖，重试节奏由 _em_fetch 自己控制。
    """
    from requests.adapters import HTTPAdapter

    s = requests.Session()
    s.mount('https://', HTTPAdapter())
    s.mount('http://', HTTPAdapter())
    return s


def _em_fetch(code: str, beg) -> Optional[pd.DataFrame]:
    """东财 K线接口单次拉取（beg=0 全量 / beg='YYYYMMDD' 增量）。

    请求规范：完整浏览器头伪装；请求前 sleep 0.5s；失败 sleep 2s 退避后重试最多 1 次；
    用无重试适配器的专用会话，避免 requests_patch 的 total=3 自动重试在失败时连续轰炸 WAF。
    """
    params = {
        'secid': _em_secid(code),
        'fields1': 'f1,f2,f3,f4,f5,f6',
        'fields2': 'f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61',
        'klt': 101,
        'fqt': 0,
        'beg': beg,
        'end': 20500101,
    }
    session = _em_session()
    for attempt in range(2):  # 首次 + 最多 1 次重试
        time.sleep(1.0)  # 降频：请求前间隔（#1431，东财限流敏感）
        try:
            r = session.get(
                'https://push2his.eastmoney.com/api/qt/stock/kline/get',
                params=params,
                headers=dict(_EM_HEADERS),
                timeout=10,
            )
            klines = (r.json().get('data') or {}).get('klines') or []
            if not klines:
                return None
            rows = []
            for line in klines:
                parts = line.split(',')
                # f51=日期, f57=成交额, f61=换手率（CSV 顺序：日期,开,收,高,低,成交量,成交额,振幅,涨跌幅,涨跌额,换手率）
                rows.append({'date': parts[0], 'amount': parts[6], 'turnover': parts[10]})
            df = pd.DataFrame(rows)
            df['date'] = pd.to_datetime(df['date'])
            df['amount'] = pd.to_numeric(df['amount'], errors='coerce')
            df['turnover'] = pd.to_numeric(df['turnover'], errors='coerce')
            df = df.dropna(subset=['amount', 'turnover']).set_index('date')
            return df if not df.empty else None
        except Exception as e:  # noqa
            _log(f'  [warn] 东财行业指数历史抓取失败({code}) 第{attempt + 1}次:', str(e)[:60])
            if attempt == 0:
                time.sleep(8)  # 长退避（#1431）：东财为突发配额后限流通道，拉长重试间隔
    return None


def _em_industry_hist(code: str) -> Optional[pd.DataFrame]:
    """东财 push2his K线接口拉行业指数历史（带本地缓存 + 增量 + 限速）。

    请求规范（东财 WAF 敏感，防封禁，见模块 docstring）：
      · 本地缓存优先：缓存新鲜（最新日期 >= 最近交易日）直接返回，0 网络请求；
      · 缓存过期只拉增量（beg=缓存最新日期），不重复全量拉取；
      · 拉取失败/无新数据时降级用缓存旧数据（无缓存则返回 None），绝不抛异常。

    返回 DataFrame（date 索引），含 amount(成交额) 与 turnover(换手率) 两列。
    """
    cached = _em_cache_load(code)
    if cached is not None and _em_cache_fresh(cached):
        _log(f'  [东财] {code} 缓存新鲜（最新 {cached.index[-1].date()}），直接复用，0 请求')
        return cached

    # 增量起点：有缓存则从缓存最新日期拉增量；无缓存则全量（beg=0）
    beg = cached.index[-1].strftime('%Y%m%d') if cached is not None else 0
    df = _em_fetch(code, beg)
    if df is None or df.empty:
        # 拉取失败/无新数据：有缓存则降级用缓存旧数据，无缓存返回 None
        if cached is not None:
            _log(f'  [东财] {code} 增量拉取失败/无新数据，降级用缓存（最新 {cached.index[-1].date()}）')
            return cached
        return None

    if cached is not None:
        # 合并增量并去重（东财 beg 可能包含起点当天），保留最新
        merged = pd.concat([cached, df])
        merged = merged[~merged.index.duplicated(keep='last')].sort_index()
        df = merged
    _em_cache_save(code, df)
    return df


def _csindex_hist(code: str, start: str = '20180101') -> Optional[pd.DataFrame]:
    """中证指数官网指数历史（**非东财**）：返回 date 索引、含 amount(成交金额) 列的 DataFrame。

    用途（#1431）：作为「成交额占比分位」维度的替代源，去除东财 push2his 单点。
    中证官网（csindex.com.cn）不提供换手率，故换手率维度仍走东财（配长退避）。
    """
    base = code.split('.')[0]
    try:
        from app.core.akshare_lazy import get_akshare

        ak = get_akshare()
        end = datetime.date.today().strftime('%Y%m%d')
        df = ak.stock_zh_index_hist_csindex(symbol=base, start_date=start, end_date=end)
        if df is None or df.empty or '成交金额' not in df.columns:
            return None
        out = df[['日期', '成交金额']].copy()
        out['日期'] = pd.to_datetime(out['日期'])
        out['成交金额'] = pd.to_numeric(out['成交金额'], errors='coerce')
        out = out.rename(columns={'成交金额': 'amount'}).dropna().set_index('日期').sort_index()
        return out if not out.empty else None
    except Exception as e:  # noqa
        _log(f'  [warn] 中证官网指数历史抓取失败({code}):', str(e)[:60])
        return None


def _amount_ratio_rank(ind_hist: Optional[pd.DataFrame], mkt_hist: Optional[pd.DataFrame]) -> Optional[dict]:
    """成交额占比分位：行业成交额 / 中证全指成交额 的历史占比序列 -> 当前占比的历史百分位。

    返回 {'amount_pct': 当前占比%, 'amount_pct_rank': 历史百分位}；历史不足 200 天返回 None。
    """
    if ind_hist is None or mkt_hist is None:
        return None
    df = pd.concat([ind_hist['amount'].rename('ind'), mkt_hist['amount'].rename('mkt')], axis=1).dropna()
    if len(df) < 200:
        return None
    ratio = df['ind'] / df['mkt']
    cur = ratio.iloc[-1]
    return {
        'amount_pct': round(cur * 100, 2),
        'amount_pct_rank': round((ratio < cur).mean() * 100, 1),
    }


def _turnover_rank(ind_hist: Optional[pd.DataFrame]) -> Optional[dict]:
    """换手率分位：行业换手率序列 -> 当前值的历史百分位。

    返回 {'turnover': 当前值, 'turnover_rank': 历史百分位}；历史不足 200 天返回 None。
    """
    if ind_hist is None:
        return None
    s = ind_hist['turnover'].dropna()
    if len(s) < 200:
        return None
    cur = s.iloc[-1]
    return {
        'turnover': round(cur, 2),
        'turnover_rank': round((s < cur).mean() * 100, 1),
    }


def _extra_dims(name: str, code: str, mkt_cs: Optional[pd.DataFrame]) -> dict:
    """两维（成交额占比分位 + 换手率分位）合并结果；任一失败对应字段为 None。

    #1431 去东财单点：
      · 成交额占比分位 → **中证指数官网**（非东财）优先，与分母同源；
      · 换手率分位     → #1502 步骤 1 起 **Wind EDB 为主**（授权源，31 行业日频
        1999 起），东财 push2his 降为兜底（限流敏感，配长退避）；两者皆不可用则 None。
    内部已 try/except 兜底，绝不抛异常阻塞主链路。
    """
    out = {'amount_pct': None, 'amount_pct_rank': None, 'turnover': None, 'turnover_rank': None}
    # 成交额：中证指数官网（非东财）
    try:
        ar = _amount_ratio_rank(_csindex_hist(code), mkt_cs)
        if ar:
            out.update(ar)
    except Exception as e:  # noqa
        _log(f'  [warn] 中证成交额分位计算失败({code}):', str(e)[:60])
    # 换手率：Wind EDB 为主（#1502），东财兜底（长退避；拿不到则该维为 None，不影响成交额维）
    try:
        from app.services.thermometer.wind_turnover import wind_turnover_rank

        tr = wind_turnover_rank(code, name)
        if tr is None:
            tr = _turnover_rank(_em_industry_hist(code))
        if tr:
            out.update(tr)
    except Exception as e:  # noqa
        _log(f'  [warn] 换手率分位计算失败({code}):', str(e)[:60])
    return out


# ───────────────── 路径B：baostock（免费，全申万一级行业，预留）─────────────────
try:
    import baostock as bs

    BAO_OK = True
except Exception:
    BAO_OK = False


def _is_index_code(code: str) -> bool:
    """粗判指数代码（`query_all_stock` 返回含指数，指数无 pbMRQ）。

    · `sh.000xxx` / `sh.950xxx` / `sh.880xxx`：上证系列指数；
    · `sz.399xxx`：深证系列指数；
    · 其余（含 `sz.000xxx` 个股，如 平安银行）视为个股。
    """
    parts = str(code).split('.')
    if len(parts) != 2:
        return True
    prefix, num = parts[0], parts[1]
    if prefix == 'sh':
        return num.startswith(('000', '950', '880'))
    if prefix == 'sz':
        return num.startswith('399')
    return False


def bao_industry_map():
    """全市场 股票->行业 映射（缓存到 json）。

    ⚠️ 口径说明（#1431 本机实测）：baostock `query_stock_industry()` 的 `industry` 字段是
    **证监会行业分类代码**（实测值形如 `J66` / `C39hzx` / `I65`），`industryClassification`
    实测为空，**并非申万一级行业名**。因此本映射**不能**用于「申万一级行业 PB」聚合——
    `industry_pb_baostock` 无法产出申万口径的行业 PB 序列，PB 分位这条免费路径实际不成立
    （详见 #1502）。保留实现仅供可能的其它用途，勿据此认为 PB 分位可由此补齐。

    迭代方式修正（#1431）：baostock 的 `rs.next()` 返回 **bool**（是否还有下一行），
    行数据须用 `rs.get_row_data()` 取。原实现 `while r := rs.next(): r[0]` 会抛
    `TypeError: 'bool' object is not subscriptable`，即该函数自加入起从未成功执行。
    """
    cache_dir = baostock_cache_dir()
    path = os.path.join(cache_dir, 'industry_map.json')
    if os.path.exists(path):
        return json.load(open(path, encoding='utf-8'))
    os.makedirs(cache_dir, exist_ok=True)
    bs.login()
    try:
        rs = bs.query_stock_industry()  # 无 code => 返回全市场
        m = {}
        while rs.next():
            row = rs.get_row_data()
            # 列序：updateDate, code, code_name, industry, industryClassification
            if len(row) > 3 and row[3]:
                m[row[1]] = row[3]
    finally:
        bs.logout()
    json.dump(m, open(path, 'w', encoding='utf-8'), ensure_ascii=False)
    return m


def bao_backfill_pb(start='2010-06-01', end=None):
    """一次性回补：全市场每支股票每日 pbMRQ -> 存 parquet。仅本机可直连 baostock 时运行。

    迭代方式修正（#1431）：同 `bao_industry_map`，行数据须用 `rs.get_row_data()`；
    原实现 `iter(rs.next, None)` 会在首轮把 `False` 当作行数据 → `TypeError`（从未成功执行）。
    """
    end = end or datetime.date.today().isoformat()
    cache_dir = baostock_cache_dir()
    os.makedirs(cache_dir, exist_ok=True)
    bs.login()
    try:
        rs = bs.query_all_stock(day=datetime.date.today().isoformat())
        codes = []
        while rs.next():
            row = rs.get_row_data()
            code = row[0] if row else ''
            if code and not _is_index_code(code):
                codes.append(code)
        _log(f'共 {len(codes)} 支股票，开始回补 pbMRQ({start}~{end})…')
        for code in codes:
            f = os.path.join(cache_dir, code.replace('.', '_') + '.parquet')
            if os.path.exists(f):
                continue
            r2 = bs.query_history_k_data_plus(code, 'date,pbMRQ', start_date=start, end_date=end, frequency='d')
            rows = []
            while r2.next():
                rows.append(r2.get_row_data())
            if rows:
                df = pd.DataFrame(rows, columns=['date', 'pbMRQ'])
                try:
                    df.to_parquet(f)
                except Exception as e:  # noqa: BLE001
                    # 环境无 parquet 引擎（pyarrow / fastparquet）时不应中断整轮回补：
                    # 回退 CSV（与 _em_cache_save 同策略）并记日志。
                    _log(f'  [warn] parquet 落盘失败({code})，回退 CSV: {str(e)[:60]}')
                    try:
                        df.to_csv(f.replace('.parquet', '.csv'), index=False)
                    except Exception as e2:  # noqa: BLE001
                        _log(f'  [warn] CSV 落盘亦失败({code}): {str(e2)[:60]}')
    finally:
        bs.logout()
    _log('回补完成。')


def industry_pb_baostock(industry_name):
    """聚合某申万一级行业成分股的每日 pbMRQ 中位数 -> 行业PB序列。"""
    m = bao_industry_map()
    codes = [c for c, ind in m.items() if ind == industry_name]
    if not codes:
        return None
    frames = []
    cache_dir = baostock_cache_dir()
    for code in codes:
        f = os.path.join(cache_dir, code.replace('.', '_') + '.parquet')
        if not os.path.exists(f):
            continue
        d = pd.read_parquet(f).copy()
        d['date'] = pd.to_datetime(d['date'])
        d['pbMRQ'] = pd.to_numeric(d['pbMRQ'], errors='coerce')
        d = d.dropna(subset=['pbMRQ']).set_index('date')['pbMRQ'].rename(code)
        frames.append(d)
    if not frames:
        return None
    panel = pd.concat(frames, axis=1)
    s = panel.median(axis=1).dropna()  # 每日取成分股 PB 中位数 = 行业PB（抗极端值）
    return s.sort_index() if not s.empty else None


# ───────────────── 路径C：tushare（申万一级全覆盖，预留）─────────────────
def industry_pb_tushare(code):
    import tushare as ts

    pro = ts.pro_api(os.getenv('TUSHARE_TOKEN'))
    df = pro.index_pb(ts_code=code, start_date='20100601')
    if df is None or df.empty:
        return None
    df['trade_date'] = pd.to_datetime(df['trade_date'], format='%Y%m%d')
    return df.dropna(subset=['pb']).set_index('trade_date')['pb'].sort_index()


# ───────────────── 拥挤度计算（三路径共用）─────────────────
def crowding(ind_pb: pd.Series, mkt_pb: pd.Series, hist_ok: bool = True) -> Optional[dict]:
    """
    拥挤度 = 行业PB / 全A中位PB 的【当前倍数】在历史(2010-06起)的百分位。
      · 倍数(multiple) 只要有当日行业PB与当日分母即可算 —— 始终返回。
      · 百分位(crowding_pct) 需要分母有 2010+ 历史；hist_ok=False 时返回 None，
        并在 note 标注「分位待历史积累」，避免用单日历史给出误导性的百分位。
    """
    ind_pb = ind_pb.dropna()
    mkt_pb = mkt_pb.dropna()
    if ind_pb.empty or mkt_pb.empty:
        return None
    ind_last = ind_pb.iloc[-1]
    mkt_last = mkt_pb.iloc[-1]
    if mkt_last <= 0:
        return None
    mult = ind_last / mkt_last

    if hist_ok:
        df = pd.concat([ind_pb.rename('ind'), mkt_pb.rename('mkt')], axis=1).dropna()
        df = df[df.index >= '2010-06-01']
        if len(df) < 200:
            return {
                'multiple': round(mult, 3),
                'crowding_pct': None,
                'ind_pb': round(ind_last, 2),
                'mkt_pb': round(mkt_last, 2),
                'history_days': len(df),
                'hist_ok': False,
            }
        df['mult'] = df['ind'] / df['mkt']
        cur = df['mult'].iloc[-1]
        return {
            'multiple': round(cur, 3),
            'crowding_pct': round((df['mult'] < cur).mean() * 100, 1),
            'ind_pb': round(ind_last, 2),
            'mkt_pb': round(mkt_last, 2),
            'history_days': len(df),
            'hist_ok': True,
        }
    # 分母仅当日点：只能给倍数，分位不可用
    return {
        'multiple': round(mult, 3),
        'crowding_pct': None,
        'ind_pb': round(ind_last, 2),
        'mkt_pb': round(mkt_last, 2),
        'history_days': 1,
        'hist_ok': False,
    }


# ───────────────── v2 接入封装 ─────────────────
def _placeholder(note: str = '行业拥挤度数据暂不可用') -> dict:
    """整组标灰占位：分母/分子缺失或不支持时返回单条 stale 记录，供前端提示。"""
    return {
        'kind': 'multi',
        'source': 'industry_crowding',
        'item_type': 'industry',
        'item_code': '__NA__',
        'item_name': '行业拥挤度',
        'data': {'crowding_pct': None, 'note': note},
        'collected_at': now_shanghai(),
        'stale': True,
    }


def _sw_share_records() -> List[dict]:
    """申万官网单源路径（#1431 兜底）：产出 31 行「成交额占比分位 + BIASn」。

    默认**启用**（#1566 验收标准 4 起）；显式置 `SW_FALLBACK_AKSHARE_ENABLED=0/false/no/off` 才停用
    （白名单逻辑保留——空值 / 乱值不改变默认，避免误设空串意外改变取数路径）。不需要这一路时显式关闭可
    省掉温度任务的这次额外请求，此时 fundfof 不可达改由 legulegu 兜底（8 个中证行业）。

    ⚠️ 归因更正（#1566）：本函数原注释把「`py_mini_racer` 内嵌 V8 的原生 FATAL 崩溃」归给这条路径
    （引用 #1511；#1512 / commit 73d052e05 据此默认关闭了本开关），**该归因不成立**——
    `index_hist_sw` 实现在 `akshare/index/index_research_sw.py`，全程只有 `requests.get` + `r.json()`，
    既不 import 也不调用 `py_mini_racer`，不可能触发 V8 崩溃。关掉它只丢这 31 个行业的
    成交额占比分位与 BIASn，对崩溃零作用（这正是 9/17 照崩的原因）。

    真因是**多线程并发构造 `MiniRacer`**（#1566），已由 `app/core/v8_guard.py` 做进程级修复。
    因此本开关的默认值不再是「防崩溃措施」，**已恢复默认开启**（#1566 验收标准 4）；申万源的
    可用性与数据质量仍按该标准另行核验，异常时用上面的显式关闭兜底。

    PB 分位（估值视角，`crowding_pct`）需行业 PB 源，本路径下为 None 并在 note 说明；
    指标口径见 `sw_industry_source`（占比分位 = 250 日滚动窗口；BIASn = 简单 MA 6/20/60）。
    """
    if os.getenv('SW_FALLBACK_AKSHARE_ENABLED', '1').strip().lower() in (
        '0',
        'false',
        'no',
        'off',
    ):
        return []
    try:
        from app.services.thermometer.sw_industry_source import (
            fetch_sw_metrics,
            list_sw_industries,
        )

        names = list_sw_industries()
        if not names:
            return []
        metrics = fetch_sw_metrics(list(names.keys()))
        if not metrics:
            return []

        note = (
            '成交额占比分位与乖离率来自申万宏源官网（非东财）；'
            '换手率分位来自 Wind EDB（#1502 步骤 1，授权源）；'
            'PB 分位需行业 PB 源（legulegu/baostock/tushare），本路径下为空'
        )
        # 换手率（#1502 步骤 1）：Wind EDB 逐行业查（精确指标名 + 文件缓存增量）。
        # 31 行业首次全量 31 次请求、之后每天增量 31 次；行业间留间隔保持克制。
        # 失败/未配置回 None —— 行为与接入前一致（该维缺失不阻塞成交额/BIAS）。
        turnover_by_code: dict = {}
        try:
            import time as _time

            from app.services.thermometer.wind_turnover import _REQUEST_GAP_SECONDS, wind_turnover_rank

            if os.getenv('WIND_MCP_URL', '').strip():
                for _code, _name in names.items():
                    try:
                        tr = wind_turnover_rank(_code, _name)
                        if tr:
                            turnover_by_code[_code] = tr
                    except Exception as e:  # noqa
                        _log(f'  [warn] Wind 换手率({_code})失败:', str(e)[:50])
                    _time.sleep(_REQUEST_GAP_SECONDS)
                _log(f'Wind 换手率：{len(turnover_by_code)}/31 行业取得分位')
        except Exception as e:  # noqa
            _log('  [warn] Wind 换手率路径异常（降级 None）:', str(e)[:60])

        records = []
        for code, name in names.items():
            m = metrics.get(code)
            if not m or m.get('amount_pct_rank') is None:
                continue
            turnover_dims = turnover_by_code.get(code) or {}
            records.append(
                {
                    'kind': 'multi',
                    'source': 'industry_crowding',
                    'item_type': 'industry',
                    'item_code': code,
                    'item_name': name,
                    'data': {
                        'crowding_pct': None,
                        'multiple': None,
                        'ind_pb': None,
                        'mkt_pb': None,
                        'history_days': m.get('history_days'),
                        'hist_ok': False,
                        'amount_pct': m.get('amount_pct'),
                        'amount_pct_rank': m.get('amount_pct_rank'),
                        'turnover': turnover_dims.get('turnover'),
                        'turnover_rank': turnover_dims.get('turnover_rank'),
                        'bias6': m.get('bias6'),
                        'bias20': m.get('bias20'),
                        'bias60': m.get('bias60'),
                        'amount_src': 'sw_industry_official',
                        'note': note,
                    },
                    'collected_at': now_shanghai(),
                    'stale': False,
                }
            )
        return records
    except Exception as e:  # noqa: BLE001
        _log('  [warn] 申万官网单源路径失败:', str(e)[:80])
        return []


def _record(name: str, code: str, c: dict) -> dict:
    """单行业有效记录 -> 扁平 multi 格式。"""
    note = f'倍数{c.get("multiple")} 行业PB{c.get("ind_pb")} 全A中位PB{c.get("mkt_pb")}' + (
        '' if c.get('hist_ok') else '；分位待历史积累'
    )
    if c.get('amount_pct_rank') is None or c.get('turnover_rank') is None:
        note += '；成交额/换手率分位暂不可用'
    return {
        'kind': 'multi',
        'source': 'industry_crowding',
        'item_type': 'industry',
        'item_code': code,
        'item_name': name,
        'data': {
            'crowding_pct': c.get('crowding_pct'),
            'multiple': c.get('multiple'),
            'ind_pb': c.get('ind_pb'),
            'mkt_pb': c.get('mkt_pb'),
            'history_days': c.get('history_days'),
            'hist_ok': c.get('hist_ok'),
            'amount_pct': c.get('amount_pct'),
            'amount_pct_rank': c.get('amount_pct_rank'),
            'turnover': c.get('turnover'),
            'turnover_rank': c.get('turnover_rank'),
            # 行业乖离率 BIASn（简单 MA 口径，#1431/#892）：与 bias 模块的 LOGBIAS 口径不同、互不替代
            'bias6': c.get('bias6'),
            'bias20': c.get('bias20'),
            'bias60': c.get('bias60'),
            'note': note,
        },
        'collected_at': now_shanghai(),
        'stale': False,
    }


def fetch_industry_crowding() -> List[dict]:
    """
    给 TemperatureJob 用的行业拥挤度抓取。

    路径优先级（2026-09-14 #1431；2026-12-07 #1502 止血调整第 0 层默认值）：
      0. **fundfof 外部临时源**（**默认关闭**，需显式 `FUNDFOF_CROWDING_ENABLED=1` 才启用）：
         31 个申万一级行业，
         综合拥挤度 + 成交额占比 / 换手率 / 60 日线上占比 / 60 日新高占比 / 融资买入占比 / 百万大单
         分位；BIASn 由 provider 内用申万官网源补齐（该接口无乖离率）；
      1. tushare（需 `TUSHARE_TOKEN`）/ baostock（需 `industry_map.json`）：申万一级 31 行业 + PB 分位；
      2. **申万宏源官网单源**（默认）：31 行业，出「成交额占比分位 + BIASn」，PB 分位需 PB 源故为空；
      3. legulegu：仅 8 个中证行业，降为最后兜底。


    Returns:
        List[dict] —— 扁平 multi 记录（每条一个行业；失败时为单条 stale 占位）。
        可直接喂给 TemperatureService.save_multi_items，无需再包装。

    任何来源失败/分母缺失 → 返回单条 stale 占位（整组优雅标灰），
    绝不抛异常阻塞 TemperatureJob 主链路。
    """
    if not HAS_AK:
        return [_placeholder('行业拥挤度依赖(akshare/pandas/requests)未安装')]

    # 0) fundfof 外部临时源（#1431；#1502 止血后默认关闭）：取到数据即优先返回 —— 它的
    #    综合拥挤度 / 成交额占比 / 换手率 / 60 日线上占比 / 60 日新高占比 / 融资买入占比 / 百万大单分位
    #    正是免费栈缺的维度；BIASn 已在 provider 内用申万官网源补齐。
    #    未显式开启（FUNDFOF_CROWDING_ENABLED 未设 / 置 0 / 空串）或该源不可达时，
    #    行为与接入前完全一致（走下面第 1~3 层）。
    fundfof_records = fetch_fundfof_crowding()
    if fundfof_records:
        return fundfof_records

    try:
        mkt, meta = market_pb_series()
        if mkt is None or mkt.dropna().empty:
            # #1431：PB 源不可用时不再整组标灰 —— 先走「申万官网单源」路径，
            # 至少让 31 行的资金热度（成交额占比分位）与行业乖离率（BIASn）可见。
            sw_records = _sw_share_records()
            if sw_records:
                _log(f'PB 源不可用，降级为申万官网单源路径（{len(sw_records)} 行：占比分位 + BIASn）')
                return sw_records
            return [
                _placeholder(
                    '分母(全A中位PB)与申万官网源均不可用：legulegu 限流/不可达且本环境无东财实时PB，'
                    '建议本机运行一次以建立历史缓存，届时行业拥挤度自动恢复。'
                )
            ]
        _log(f'市场分母: 全A中位PB={mkt.iloc[-1]:.2f} ({mkt.index[-1].date()}) 来源={meta["src"]}')

        # 选路径（2026-09-14 #1431 调整优先级）：
        #   1) tushare / baostock：覆盖申万一级全部 31 个行业，且能同时出 PB 分位 → 最优；
        #   2) 申万宏源官网单源：31 行业、零东财，出「成交额占比分位 + BIASn」（PB 分位需 PB 源）
        #      —— 作为默认路径，避免回落成「只有 8 个中证行业」的 legulegu 口径（决策 D：对齐 31 个申万行业）；
        #   3) legulegu：仅 8 个中证行业且依赖其免费额度，降为最后兜底。
        if os.getenv('TUSHARE_TOKEN'):
            mode, src, fetcher = 'tushare', SW_INDUSTRY, industry_pb_tushare
            _log('路径: Tushare(申万一级 31 行业全覆盖)')
        elif BAO_OK and os.path.exists(os.path.join(baostock_cache_dir(), 'industry_map.json')):
            return _fetch_baostock_all(mkt, meta)
        else:
            sw_records = _sw_share_records()
            if sw_records:
                _log(f'路径: 申万官网单源（{len(sw_records)} 行业：成交额占比分位 + BIASn；PB 分位需 PB 源）')
                return sw_records
            mode, src, fetcher = 'legulegu', LEGULEGU_INDUSTRY, industry_pb_legulegu
            _log('路径: legulegu(免费·仅 8 个中证行业，最后兜底)')

        records = []
        # 两维分母：中证全指 000985 成交额历史（**中证指数官网，非东财**；仅 legulegu 路径需要，循环外拉一次复用）
        mkt_cs = _csindex_hist('000985.SH') if mode == 'legulegu' else None
        for name, code in src.items():
            try:
                s = fetcher(code)
                time.sleep(1.5)  # 数据源请求之间保持间隔（限流敏感，见模块 docstring 请求规范）
                if s is None or s.empty:
                    continue
                c = crowding(s, mkt, meta.get('hist_ok', False))
                if c is None:
                    continue
                if mode == 'legulegu':
                    # 两维：成交额占比分位（中证官网） + 换手率分位（#1502 Wind 为主，东财兜底）
                    c.update(_extra_dims(name, code, mkt_cs))
                records.append(_record(name, code, c))
            except Exception as e:  # noqa
                _log(f'  {name} 异常: {str(e)[:40]}')
                continue
        return records or [_placeholder('行业PB数据源(legulegu)暂不可用，未取到任何行业；建议本机运行一次建立缓存。')]
    except Exception as e:  # noqa
        logger.warning(f'行业拥挤度计算失败（已优雅标灰）: {e}')
        return [_placeholder(f'行业拥挤度计算异常: {str(e)[:80]}')]


def _fetch_baostock_all(mkt, meta) -> List[dict]:
    """baostock 路径：聚合全申万一级行业（覆盖更全）。"""
    from collections import Counter

    m = bao_industry_map()
    keep = {k: c for k, c in Counter(m.values()).items() if c >= 10}
    records = []
    for name in sorted(keep):
        try:
            s = industry_pb_baostock(name)
            if s is None or s.empty:
                continue
            c = crowding(s, mkt, meta.get('hist_ok', False))
            if c is None:
                continue
            records.append(_record(name, name, c))
        except Exception as e:  # noqa
            _log(f'  {name} 异常: {str(e)[:40]}')
            continue
        time.sleep(0.05)
    return records or [_placeholder('baostock 缓存缺失：需先运行 bao_backfill_pb 建立历史')]
