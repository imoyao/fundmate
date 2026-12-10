# -*- coding: utf-8 -*-
"""akshare 适配器 —— 行情域：个股 / ETF 日线与全市场名录。"""

import time
from datetime import date, timedelta
from typing import List, Optional

import requests
from loguru import logger

from app.core.symbol_utils import (
    derive_security_type,
    get_normalizer,
    market_of_cn_a_code,
    split_symbol,
)
from app.services.adapters.akshare_adapter.core import (
    _NO_WINDOW_SEC_TYPES,
    _em_kline_breaker,
)


class AksharePriceMixin:
    """见包 docstring：price 域的取数方法。"""

    def fetch_stock_price(
        self,
        symbol: str,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> List[dict]:
        """获取场内证券历史日线（按品类分派数据源：股票 / ETF / 可转债）。

        口径（#1104 场内拍板）：`close` 存**未复权**收盘价——最新价展示、持仓盈亏、
        每日收益日历都用它；`adj_close` 存**前复权**收盘价——区间收益 / 回撤 /
        收益率曲线用它。两者不可混用：前复权价在分红除权时会整体重算，若拿它当
        「当日收盘价」写进 `positions.current_price`，历史值与盈亏会随之漂移
        （原实现 `adjust='qfq'` 且 `adj_close` 直接等于 `close`，等于没有区分口径）。

        数据源：
        - 股票：新浪 `stock_zh_a_daily`（沪 `sh600519` / 深 `sz000001`）
        - ETF：腾讯 `stock_zh_a_hist_tx`（主，支持服务端复权）→ 东财 `fund_etf_hist_em`
          （备，带熔断）→ 新浪 `fund_etf_hist_sina`（保底，无复权）——主源切换依据
          见 `_fetch_etf_frame` docstring；`source` 按**实际命中**的源打标
        - 可转债：新浪 `bond_zh_hs_cov_daily`，不做复权（转股 / 强赎不改变历史成交价）

        Returns:
            包含字段: symbol, trade_date, open, high, low, close, volume, adj_close, source
        """
        from app.core.akshare_lazy import get_akshare

        ak = get_akshare()
        market, code = split_symbol(symbol)
        if not market or not code:
            logger.warning(f'无法解析场内代码: {symbol}')
            return []

        # 调用方显式给出窗口时才一律本地裁剪；未给出时沿用「数据源返回即结果」的原契约
        explicit_window = start_date is not None or end_date is not None
        if start_date is None:
            start_date = date.today() - timedelta(days=365)
        if end_date is None:
            end_date = date.today()

        sec_type = derive_security_type(code, market) or 'stock'
        try:
            raw, raw_source = self._fetch_daily_frame(ak, sec_type, market, code, start_date, end_date, adjust='')
            if raw is None or raw.empty:
                logger.info(f'{symbol} 在 {start_date} ~ {end_date} 无行情数据')
                return []

            adj_map = self._fetch_adj_close_map(ak, sec_type, market, code, start_date, end_date)

            records = []
            for _, row in raw.iterrows():
                trade_date = self._to_date(row.get('date'))
                close = self._num(row.get('close'))
                if trade_date is None or close is None:
                    continue
                # 本地区间裁剪：可转债接口（bond_zh_hs_cov_daily）与 ETF 的新浪保底
                # **不接受日期参数**，会一次吐回全部历史（实测 1231 行），不裁就会把
                # 无关历史整段搬去写库；股票与 ETF 的腾讯/东财已由接口按参数过滤。
                if (explicit_window or sec_type in _NO_WINDOW_SEC_TYPES) and (
                    trade_date < start_date or trade_date > end_date
                ):
                    continue
                volume = self._num(row.get('volume'))
                # 东财 ETF K 线的成交量单位是「手」，腾讯/新浪是「股」——统一按「股」
                # 入库，否则备源切换会在同一序列里留下 ~100 倍断崖（2026-10-14 实测
                # 三只 ETF 均为 ×100；库里 SH563530 已存在新浪回退写入的「股」行）
                if volume is not None and sec_type == 'etf' and raw_source == 'akshare_em':
                    volume *= 100
                records.append(
                    {
                        'symbol': symbol,
                        'trade_date': trade_date,
                        'open': self._num(row.get('open')),
                        'high': self._num(row.get('high')),
                        'low': self._num(row.get('low')),
                        'close': close,
                        'volume': volume,
                        # 前复权价缺失时回退未复权价，宁可口径降级也不留空
                        'adj_close': adj_map.get(trade_date, close),
                        # 按实际命中的源打标（此前 ETF 一律硬编码 akshare_em，新浪
                        # 回退写入的行也被错标，产品详情页脚注会指错数据来源）
                        'source': raw_source,
                    }
                )

            logger.debug(f'{symbol}({sec_type}) 获取到 {len(records)} 条行情')
            return records

        except Exception as e:
            logger.error(f'获取 {symbol} 历史行情失败: {e}')
            return []

    # 东财日线中文列 → 统一英文列（新浪两个接口本身已是英文列）
    _EM_DAILY_COLUMN_MAP = {
        '日期': 'date',
        '开盘': 'open',
        '收盘': 'close',
        '最高': 'high',
        '最低': 'low',
        '成交量': 'volume',
    }

    def _fetch_daily_frame(
        self, ak, sec_type: str, market: str, code: str, start_date: date, end_date: date, adjust: str
    ):
        """按品类取日线 DataFrame，列名统一为 date/open/high/low/close/volume（#1104）。

        返回 ``(df, source)``——source 是实际命中的数据源码（`akshare_tx` /
        `akshare_em` / `akshare_sina`），供入库打标；取不到数据时为 ``(None, '')``。
        """
        if sec_type == 'etf':
            df, source = self._fetch_etf_frame(ak, market, code, start_date, end_date, adjust)
        elif sec_type == 'bond':
            # 可转债接口无复权参数
            df = ak.bond_zh_hs_cov_daily(symbol=f'{market.lower()}{code}')
            source = 'akshare_sina'
        else:
            df = ak.stock_zh_a_daily(
                symbol=f'{market.lower()}{code}',
                start_date=start_date.strftime('%Y-%m-%d'),
                end_date=end_date.strftime('%Y-%m-%d'),
                adjust=adjust,
            )
            source = 'akshare_sina'
        # rename 对不存在的列无副作用：新浪两接口本身是英文列，东财是中文列
        return (None if df is None else df.rename(columns=self._EM_DAILY_COLUMN_MAP)), source

    def _fetch_etf_frame(self, ak, market: str, code: str, start_date: date, end_date: date, adjust: str):
        """ETF 日线：腾讯优先（支持复权），失败回退东财（备源，带熔断），再退新浪（无复权）。

        为什么主源是腾讯（2026-10-14 拍板）：
        - 东财 push2his 对本机 IP 级封锁反复发作（2026-09-22 时通时断、10-01、
          10-14 全断，akshare 社区同类 issue 2 年 12+ 条），腾讯源社区 3 年 0 封禁投诉；
        - 数据质量实测零差异：3 只 ETF × 252 天重叠，close 与 qfq 均与东财逐位一致
          （2026-10-14 交叉验证）；
        - 腾讯支持服务端 qfq/hfq、接受日期参数、新鲜度到当日盘中，不输东财。

        回退语义：
        - 新浪保底（fund_etf_hist_sina）不支持复权参数，仅 adjust='' 时可用；
          复权请求在腾讯与东财都失败时返回 None，由 `_fetch_adj_close_map` 让
          adj_close 回退 close；
        - 新浪源返回全历史且无日期参数，区间裁剪由 `fetch_stock_price` 统一完成；
        - 东财连续连接级失败会触发模块级熔断（见 `_EmKlineBreaker`）：打开期间
          跳过东财直接走新浪保底，不再白烧重试。

        腾讯源按年份分页、带 tqdm 进度条输出（增量窗口通常只触发 1~2 次请求），量级可接受。
        返回 ``(df, source)``；三源皆空时 adjust='' 返回 (空 df 或 None, '')。
        """
        tx_symbol = f'{market.lower()}{code}'
        # 1) 腾讯主源（支持 adjust='' / 'qfq' / 'hfq'，YYYYMMDD 窗口）
        try:
            df = ak.stock_zh_a_hist_tx(
                symbol=tx_symbol,
                start_date=start_date.strftime('%Y%m%d'),
                end_date=end_date.strftime('%Y%m%d'),
                adjust=adjust,
            )
            if df is not None and not df.empty:
                return df, 'akshare_tx'
        except Exception as e:
            self.logger.warning(f'腾讯 ETF 日线失败（{code} adjust={adjust!r}）: {e}')

        # 2) 东财备源（熔断器管辖）
        now = time.time()
        if _em_kline_breaker.should_skip(now):
            self.logger.debug(f'东财熔断打开中，跳过 {code} adjust={adjust!r} 的东财请求')
        else:
            try:
                df = ak.fund_etf_hist_em(
                    symbol=code,
                    period='daily',
                    start_date=start_date.strftime('%Y%m%d'),
                    end_date=end_date.strftime('%Y%m%d'),
                    adjust=adjust,
                )
                if df is not None and not df.empty:
                    _em_kline_breaker.record_success()
                    return df, 'akshare_em'
            except Exception as e:
                # 仅连接级异常计入熔断；解析错等业务异常不影响熔断状态
                if isinstance(e, (requests.exceptions.ConnectionError, requests.exceptions.Timeout)):
                    _em_kline_breaker.record_connection_failure(now)
                self.logger.warning(f'东财 ETF 日线失败（{code} adjust={adjust!r}）: {e}')

        # 3) 新浪保底（无复权，仅 adjust=''；异常向上抛，由 fetch_stock_price 统一兜底）
        if adjust:
            return None, ''
        df = ak.fund_etf_hist_sina(symbol=tx_symbol)
        return (df, 'akshare_sina') if df is not None else (None, '')

    def _fetch_adj_close_map(self, ak, sec_type: str, market: str, code: str, start_date: date, end_date: date) -> dict:
        """前复权收盘价 {trade_date: close}；取不到返回空 dict，由调用方回退 close。"""
        if sec_type == 'bond':
            return {}
        try:
            df, _source = self._fetch_daily_frame(ak, sec_type, market, code, start_date, end_date, adjust='qfq')
            if df is None or df.empty:
                return {}
            out = {}
            for _, row in df.iterrows():
                d = self._to_date(row.get('date'))
                c = self._num(row.get('close'))
                if d is not None and c is not None:
                    out[d] = c
            return out
        except Exception as e:
            self.logger.warning(f'{code} 前复权价获取失败，adj_close 回退 close: {e}')
            return {}

    def fetch_stock_list(self, market: Optional[str] = None) -> List[dict]:
        """获取 A 股股票（含沪深北）"""
        from app.core.akshare_lazy import get_akshare

        ak = get_akshare()

        try:
            df = ak.stock_info_a_code_name()
            if df is None or df.empty:
                return []

            normalizer = get_normalizer()
            records = []
            for _, row in df.iterrows():
                raw_code = str(row['code'])
                normalized, mkt, _ = normalizer.normalize(raw_code)
                if normalized:
                    records.append(
                        {
                            'symbol': normalized,
                            'name': str(row['name']),
                            'market': mkt or 'CN_A',
                            'type': 'stock',
                            'currency': 'CNY',
                        }
                    )
            return records
        except Exception as e:
            logger.error(f'获取股票列表失败: {e}')
            return []

    def fetch_security_catalog(self) -> List[dict]:
        """场内证券名录：A 股个股 + ETF + 可转债，三源合并（#1104）。

        为什么需要它：securities 表原先只登记 A 股个股（实测 5525 条全是 type='stock'），
        而 `PriceHistorySyncJob._get_security_map` 按 symbol 查该表，查不到直接 continue
        —— 持仓里的 8 只 ETF、8 只可转债因此**永远拿不到日线**（实测 price_history 0 行），
        自选页「最新价」只能回落到导入当天的快照。本方法是整条场内日线链路的前置。

        symbol 一律归一为「交易所前缀 + 6 位代码」，与持仓/自选的存储规范一致
        （`SZ159857` 而非 `159857`）——否则名录登记了也对不上目标池。
        单个子源失败只告警不抛错，不影响其余两源（名录属于可重建的元数据）。
        """
        from app.core.akshare_lazy import get_akshare

        ak = get_akshare()
        records: List[dict] = []
        seen = set()

        # 1) A 股个股：沿用既有 normalizer 链路，保证与存量 symbol 规范完全一致
        for item in self.fetch_stock_list():
            sym = item.get('symbol')
            if sym and sym not in seen:
                seen.add(sym)
                records.append(item)

        # 2) ETF + 3) 可转债：单源/单源组失败只告警，不影响其余来源
        for raw_code, raw_name in self._etf_catalog_rows(ak):
            self._add_catalog_record(records, seen, raw_code, raw_name, 'etf')
        for raw_code, raw_name in self._bond_catalog_rows(ak):
            self._add_catalog_record(records, seen, raw_code, raw_name, 'bond')

        self.logger.info(f'场内证券名录合并完成：{len(records)} 条（个股 + ETF + 可转债）')
        return records

    @staticmethod
    def _add_catalog_record(records: List[dict], seen: set, raw_code, raw_name, sec_type: str) -> None:
        """把一条名录行归一为「交易所前缀 + 6 位代码」后入列（同码去重）。"""
        code = str(raw_code or '').strip()
        market = market_of_cn_a_code(code)
        if not code or not market:
            return
        symbol = f'{market}{code}'
        if symbol in seen:
            return
        seen.add(symbol)
        records.append(
            {
                'symbol': symbol,
                'name': (str(raw_name or '').strip() or symbol)[:100],
                'market': 'CN_A',
                'type': sec_type,
                'currency': 'CNY',
            }
        )

    def _etf_catalog_rows(self, ak) -> List[tuple]:
        """ETF 名录行：东财 spot 优先，失败回退同花顺 ETF 名录（两源都给裸 6 位代码）。

        为什么必须带回退：2026-09-22 实测 fund_etf_spot_em 的 push2delay 域名
        直接 RemoteDisconnected，单源会让 8 只 ETF 持仓继续留在名录之外。
        """
        try:
            df = ak.fund_etf_spot_em()
            if df is not None and not df.empty:
                return [(self._cell(row, '代码'), self._cell(row, '名称')) for _, row in df.iterrows()]
        except Exception as e:
            self.logger.warning(f'东财 ETF 名录失败，回退同花顺: {e}')
        return [(item.get('code'), item.get('name')) for item in self.fetch_etf_list_ths()]

    def _bond_catalog_rows(self, ak) -> List[tuple]:
        """可转债名录行（bond_zh_cov，代码为裸 6 位）；失败返回空、只告警。"""
        try:
            df = ak.bond_zh_cov()
            if df is not None and not df.empty:
                return [
                    (
                        self._cell(row, '债券代码', '转债代码', '代码'),
                        self._cell(row, '债券简称', '转债简称', '名称'),
                    )
                    for _, row in df.iterrows()
                ]
        except Exception as e:
            self.logger.warning(f'获取可转债名录失败（不影响个股/ETF）: {e}')
        return []

    def fetch_daily_spot_all(self) -> List[dict]:
        """获取全市场 A 股当日实时行情（作为日线数据），仅用于增量同步"""
        from app.core.akshare_lazy import get_akshare

        ak = get_akshare()

        try:
            df = ak.stock_zh_a_spot_em()
            if df is None or df.empty:
                return []

            normalizer = get_normalizer()
            records = []
            for _, row in df.iterrows():
                raw_code = str(row['代码'])
                normalized, _, _ = normalizer.normalize(raw_code)
                if not normalized:
                    continue
                records.append(
                    {
                        'symbol': normalized,
                        'trade_date': date.today(),  # 注意：非交易日可能无数据，届时由调用方处理
                        'open': row['今开'],
                        'high': row['最高'],
                        'low': row['最低'],
                        'close': row['最新价'],
                        'volume': row['成交量'],
                        'adj_close': row['最新价'],  # 当日无复权，用最新价代替
                        'source': 'akshare_spot',
                    }
                )
            return records
        except Exception as e:
            logger.error(f'获取实时行情失败: {e}')
            return []

    def fetch_etf_list(self) -> List[dict]:
        """全市场 ETF 名录（ak.fund_etf_spot_em 的 代码/名称，#1285 §3.8）。

        ⚠️ 该接口**不含「跟踪标的」字段**（2026-09-11 实测 1605 只全无），交易所 ETF
        规模表同样无标的指数 —— 故跨渠道关联只能靠**名称匹配**（见 channel_link_job）。
        返回 [{code, name}]，行情字段此处不用。
        """
        from app.core.akshare_lazy import get_akshare

        ak = get_akshare()
        try:
            df = ak.fund_etf_spot_em()
            if df is None or df.empty:
                return []
            out = []
            for _, row in df.iterrows():
                code = str(self._cell(row, '代码') or '').strip()
                name = str(self._cell(row, '名称') or '').strip()
                if not code or not name:
                    continue
                out.append({'code': code, 'name': name})
            self.logger.info(f'获取到 {len(out)} 只 ETF 名录')
            return out
        except Exception as e:
            self.logger.error(f'获取 ETF 名录失败: {e}')
            return []

    def fetch_etf_list_ths(self) -> List[dict]:
        """同花顺 ETF 名录（ak.fund_etf_category_ths「基金名称」= **基金全称**，#1413）。

        为什么还要这一路：跨渠道关联靠名称匹配，而**匹配成败取决于文本源**
        （2026-09-11 实测，见 services/sync/name_match.py docstring）——
        东财 `fund_etf_spot_em` 给的是**交易所场内简称**（「通信ETF国泰」），指数名被压没了；
        同花顺给的是**基金全称**（「国泰中证全指通信设备ETF」），保留完整指数名，
        与 `index_catalog` 的名录才能对上。
        实测覆盖率：东财简称 45.2% → 同花顺全称 89.0%（毛）/ 67.3%（过滤后落库口径）。

        返回 [{code, name}]；查询失败返回空列表，由调用方回退东财简称（**不阻断**主链路）。
        """
        from app.core.akshare_lazy import get_akshare

        ak = get_akshare()
        try:
            df = ak.fund_etf_category_ths(symbol='ETF基金')
            if df is None or df.empty:
                return []
            out = []
            for _, row in df.iterrows():
                code = str(self._cell(row, '基金代码') or '').strip()
                name = str(self._cell(row, '基金名称') or '').strip()
                if not code or not name:
                    continue
                out.append({'code': code, 'name': name})
            self.logger.info(f'获取到 {len(out)} 只 ETF 全称名录（同花顺）')
            return out
        except Exception as e:
            self.logger.warning(f'获取同花顺 ETF 名录失败（回退东财简称）: {e}')
            return []
