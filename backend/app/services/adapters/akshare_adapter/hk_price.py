# -*- coding: utf-8 -*-
"""港股日线 Mixin：新浪 ``stock_hk_daily``。

独立成域的理由与 price.py 分家时一致：A 股 / ETF / 可转债的取数、复权、裁剪
口径各不相同，港股又多一层「代码形态转换 + 全历史本地裁剪」，塞回 price.py
会把已冻结的服务体积基线顶破。本模块只负责取数与字段映射，代码形态转换
复用 ``services.hk_security_basics.to_security_code``（单一真相源）。
"""

from datetime import date, timedelta
from typing import List, Optional

from loguru import logger


class AkshareHKPriceMixin:
    """港股行情域（由 ``AkshareAdapter`` 组合，调用方导入路径不变）。"""

    def fetch_stock_price(
        self,
        symbol: str,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> List[dict]:
        """港股在 A 股拆分器之前分流；其余代码原样委托给 ``AksharePriceMixin``。

        放在独立 Mixin 而非改 ``price.py`` 的 ``fetch_stock_price``：后者只认
        SH/SZ/BJ 的 split_symbol 语义被多处存量单测钉死，A 股链路一行不动最安全。
        """
        from app.core.akshare_lazy import get_akshare
        from app.services.securities.hk_security_basics import to_security_code

        hk_code = to_security_code(symbol)
        if hk_code:
            return self._fetch_hk_price_records(get_akshare(), symbol, hk_code[:-3], start_date, end_date)
        return super().fetch_stock_price(symbol, start_date, end_date)

    def _fetch_hk_price_records(
        self,
        ak,
        symbol: str,
        hk_code: str,
        start_date: Optional[date],
        end_date: Optional[date],
    ) -> List[dict]:
        """港股日线：新浪 ``stock_hk_daily``，未复权原值入 close、前复权值入 adj_close。

        - 口径与 A 股一致（#1104）：`close` 供最新价/盈亏，`adj_close` 供区间收益；
        - 接口**不接受日期窗口**、一次吐回全历史（00700 实测 5535 行），必须本地裁剪，
          否则一次同步会把十几年无关历史整段写进 price_history；
        - 前复权因子另走一次请求，失败只把 adj_close 回退成 close，不丢当日行情；
        - 单只港股一次同步最多两次**串行**请求，按标的逐个采，不并发、不重试轰炸。
        """
        if start_date is None:
            start_date = date.today() - timedelta(days=365)
        if end_date is None:
            end_date = date.today()

        try:
            raw = ak.stock_hk_daily(symbol=hk_code, adjust='')
            if raw is None or raw.empty:
                logger.info(f'{symbol} 港股未复权日线为空')
                return []

            adj_map: dict = {}
            try:
                adj_df = ak.stock_hk_daily(symbol=hk_code, adjust='qfq')
                if adj_df is not None and not adj_df.empty:
                    for _, row in adj_df.iterrows():
                        d = self._to_date(row.get('date'))
                        c = self._num(row.get('close'))
                        if d is not None and c is not None:
                            adj_map[d] = c
            except Exception as e:
                # 复权因子源偶尔返回非预期文本，降级不阻断未复权行情
                self.logger.warning(f'{symbol} 港股前复权价获取失败，adj_close 回退 close: {e}')

            records = []
            for _, row in raw.iterrows():
                trade_date = self._to_date(row.get('date'))
                close = self._num(row.get('close'))
                if trade_date is None or close is None:
                    continue
                if trade_date < start_date or trade_date > end_date:
                    continue
                records.append(
                    {
                        'symbol': symbol,  # 保留调用方形态（HK00700），与 price_history 目标池一致
                        'trade_date': trade_date,
                        'open': self._num(row.get('open')),
                        'high': self._num(row.get('high')),
                        'low': self._num(row.get('low')),
                        'close': close,
                        'volume': self._num(row.get('volume')),
                        'adj_close': adj_map.get(trade_date, close),
                        'source': 'akshare_sina',
                    }
                )

            logger.debug(f'{symbol}(hk) 获取到 {len(records)} 条行情')
            return records

        except Exception as e:
            logger.error(f'获取 {symbol} 港股历史行情失败: {e}')
            return []
