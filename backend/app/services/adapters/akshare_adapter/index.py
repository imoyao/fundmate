# -*- coding: utf-8 -*-
"""akshare 适配器 —— 指数域：成分股、名录与估值。

#3600：``[]`` 仅表示「无覆盖」，真失败抛 ``SBException`` 由 job 记 errors。
"""

from typing import List

from app.core.exceptions import ErrorCode, SBException


def _fetch_error(source: str, code: str, exc: Exception) -> SBException:
    """把上游异常包成统一的数据源异常（保留原始错误文本供 job 记 errors）。"""
    return SBException(
        code=ErrorCode.DATA_SOURCE_ERROR.code,
        message=f'{source} 获取失败 {code}: {exc}',
        status_code=503,
    )


class AkshareIndexMixin:
    """见包 docstring：index 域的取数方法。"""

    def fetch_index_constituents_csindex(self, index_code: str) -> List[dict]:
        """中证系指数成分（ak.index_stock_cons_csindex）。

        返回 [{symbol, stock_name, index_name}]；非中证系「无文件」返回 ``[]`` 回退 sina，
        其余异常抛 ``SBException``。
        """
        from app.core.akshare_lazy import get_akshare

        ak = get_akshare()
        try:
            df = ak.index_stock_cons_csindex(symbol=index_code)
            if df is None or df.empty:
                return []
            out = []
            for _, row in df.iterrows():
                out.append(
                    {
                        'symbol': str(row.get('成分券代码', '')).strip(),
                        'stock_name': str(row.get('成分券名称', '')),
                        'index_name': str(row.get('指数名称', '')),
                    }
                )
            return out
        except Exception as e:
            if self._is_no_coverage_error(e):
                self.logger.info(f'csindex 无 {index_code} 成分文件，回退 sina')
                return []
            raise _fetch_error('csindex 成分', index_code, e) from e

    @staticmethod
    def _is_no_coverage_error(exc: Exception) -> bool:
        """404 / 空 Excel = 合法空；其余（网络 / 列名变更）是真故障。"""
        if '404' in str(exc):
            return True
        from pandas.errors import EmptyDataError

        return isinstance(exc, EmptyDataError)

    def fetch_index_constituents_sina(self, index_code: str) -> List[dict]:
        """新浪指数成分（ak.index_stock_cons），csindex 系列缺失时的回退。

        返回 [{symbol, stock_name, in_date}]。
        """
        from app.core.akshare_lazy import get_akshare

        ak = get_akshare()
        try:
            df = ak.index_stock_cons(symbol=index_code)
            if df is None or df.empty:
                return []
            has_date = '日期' in df.columns
            out = []
            for _, row in df.iterrows():
                out.append(
                    {
                        'symbol': str(row.get('品种代码', '')).strip(),
                        'stock_name': str(row.get('品种名称', '')),
                        'in_date': str(row.get('日期', '')) if has_date else None,
                    }
                )
            return out
        except Exception as e:
            raise _fetch_error('sina 成分', index_code, e) from e

    def fetch_index_catalog(self) -> List[dict]:
        """新浪指数名录（ak.index_stock_info），#1286/#1365 聚合搜索底座之三源之一。

        返回 [{index_code, name, exchange, source}]，归一化为 SH000300 形态。

        兼容两种 akshare 版本形态（#1366 实测）：
        - 旧版：中文列名（代码/名称），代码带 sh/sz 前缀 → 直接拆前缀；
        - 新版（≥1.18.x）：英文列名（index_code/display_name），裸 6 位码无前缀
          → 按交易所惯例归属（39 开头=SZ，其余=SH）；归属歧义由三源去重优先级
          （csindex/cni 后到覆盖不可能——sina 优先，但归属错误风险已被
          「名录仅收录指数、000xxx 沪 / 399xxx 深」的惯例约束收敛）。
        """
        from app.core.akshare_lazy import get_akshare

        ak = get_akshare()
        try:
            df = ak.index_stock_info()
            if df is None or df.empty:
                return []
            code_col = self._pick_col(df, ('index_code', '代码'))
            name_col = self._pick_col(df, ('display_name', '名称', '简称'))
            out = []
            for _, row in df.iterrows():
                raw = str(row[code_col]).strip().lower()
                if not raw:
                    continue
                exchange = ''
                if raw.startswith('sh'):
                    exchange, index_code = 'SH', raw[2:]
                elif raw.startswith('sz'):
                    exchange, index_code = 'SZ', raw[2:]
                elif len(raw) == 6 and raw.isdigit():
                    # 新版裸码：39 开头为深交所指数，其余（000/880/950 等）归沪
                    index_code = raw
                    exchange = 'SZ' if raw.startswith('39') else 'SH'
                else:
                    index_code = raw
                out.append(
                    {
                        'index_code': index_code,
                        'name': str(row[name_col]).strip(),
                        'exchange': exchange,
                        'source': 'sina',
                    }
                )
            return out
        except Exception as e:
            self.logger.warning(f'新浪指数名录获取失败: {e}')
            return []

    def fetch_index_catalog_csindex(self) -> List[dict]:
        """中证指数官网全量名录（ak.index_csindex_all），#1365 三源合并之中证源。

        中证专属代码唯一来源：930950（中证偏股基金）/932000（中证2000）/
        000510（中证A500）等。exchange 记 'CSI' 作统一编码命名空间前缀。
        """
        from app.core.akshare_lazy import get_akshare

        ak = get_akshare()
        try:
            df = ak.index_csindex_all()
            if df is None or df.empty:
                return []
            code_col = self._pick_col(df, ('指数代码', '代码'))
            name_col = self._pick_col(df, ('简称', '名称'))
            return [
                {
                    'index_code': str(r[code_col]).strip().zfill(6),
                    'name': str(r[name_col]).strip(),
                    'exchange': 'CSI',
                    'source': 'csindex',
                }
                for _, r in df.iterrows()
                if str(r[code_col]).strip()
            ]
        except Exception as e:
            self.logger.warning(f'中证指数名录获取失败: {e}')
            return []

    def fetch_index_valuation_csindex(self, index_code: str) -> List[dict]:
        """中证指数**官方**估值（ak.stock_zh_index_value_csindex，#1285/#1394）。

        读 csindex OSS 的 indicator.xls；免 cookie、按指数代码。官方列名为
        「市盈率1 / 市盈率2 / 股息率1 / 股息率2」，**原样返回**不做主观口径改写
        （口径提示见 IndexValuation 模型注释）。

        注意：官方文件仅下发近约 20 个交易日，故本接口**不能**用于计算历史分位。
        无估值文件的指数会抛错，由 Job 静默跳过。
        """
        from app.core.akshare_lazy import get_akshare

        ak = get_akshare()
        try:
            df = ak.stock_zh_index_value_csindex(symbol=index_code)
            if df is None or df.empty:
                return []
            out = []
            for _, row in df.iterrows():
                d = self._parse_dividend_date(self._cell(row, '日期'))
                if not d:
                    continue
                out.append(
                    {
                        'index_code': index_code,
                        'index_name': str(self._cell(row, '指数中文简称', '指数中文全称') or ''),
                        'trade_date': d,
                        'pe_1': self._num(self._cell(row, '市盈率1')),
                        'pe_2': self._num(self._cell(row, '市盈率2')),
                        'dividend_yield_1': self._num(self._cell(row, '股息率1')),
                        'dividend_yield_2': self._num(self._cell(row, '股息率2')),
                        'source': 'csindex',
                    }
                )
            return out
        except Exception as e:
            if self._is_no_coverage_error(e):
                self.logger.info(f'中证指数 {index_code} 无官方估值文件（合法空）')
                return []
            raise _fetch_error('中证指数估值', index_code, e) from e

    # 乐咕乐股侧的中文 symbol → 裸 6 位码（#1407 分位基线）。
    # 2026-10-11 实测（akshare 1.18.91）：这 9 个宽基 PE/PB 双成功；深证成指 / 创业板指 /
    # 行业类（消费 / 医疗 / 白酒…）乐咕均 KeyError 无覆盖，A500（000510）/ 中证2000（932000）
    # 同样无源——无源指数不进基线，分位由读路径降级为 None。
    LG_INDEX_NAMES: dict[str, str] = {
        '000016': '上证50',
        '000010': '上证180',
        '000009': '上证380',
        '000015': '上证红利',
        '000300': '沪深300',
        '000903': '中证100',
        '000905': '中证500',
        '000906': '中证800',
        '000852': '中证1000',
    }

    def fetch_index_pe_lg(self, index_code: str) -> List[dict]:
        """乐咕乐股月频 PE 序列（ak.stock_index_pe_lg，#1407 分位基线）。

        返回**全历史**月频序列（实测约 21 年、260 点），近 5 年窗口的裁剪由 Job 负责
        （窗口是产品口径，不属于数据源层）。只取「滚动市盈率」单列——#1407 拍板的
        分位口径，其余 7 个口径列（等权 / 静态 / 中位数…）不落库，避免口径堆砌。

        乐咕返回月频（月末采样），**不是日频**；无覆盖 KeyError → ``[]`` 合法空，
        其余异常抛 ``SBException``。
        """
        from app.core.akshare_lazy import get_akshare

        name = self.LG_INDEX_NAMES.get(index_code)
        if not name:
            return []
        ak = get_akshare()
        try:
            df = ak.stock_index_pe_lg(symbol=name)
            if df is None or df.empty:
                return []
            out = []
            for _, row in df.iterrows():
                d = self._parse_dividend_date(self._cell(row, '日期'))
                if not d:
                    continue
                pe = self._num(self._cell(row, '滚动市盈率'))
                if pe is None:
                    continue
                out.append(
                    {
                        'index_code': index_code,
                        'index_name': name,
                        'trade_date': d,
                        'pe_ttm': pe,
                        'source': 'lg',
                    }
                )
            return out
        except Exception as e:
            if isinstance(e, KeyError):
                self.logger.info(f'乐咕对 {index_code}({name}) 无覆盖（合法空）')
                return []
            raise _fetch_error('乐咕乐股指数 PE', index_code, e) from e

    def fetch_index_catalog_cni(self) -> List[dict]:
        """国证指数官网全量名录（ak.index_all_cni），#1365 三源合并之国证源。

        国证专属代码唯一来源：399303（国证2000）/399317（国证A指，
        万得全A 881001 的权威免费替代）等。exchange 记 'CNI'。
        """
        from app.core.akshare_lazy import get_akshare

        ak = get_akshare()
        try:
            df = ak.index_all_cni()
            if df is None or df.empty:
                return []
            code_col = self._pick_col(df, ('指数代码', '代码'))
            name_col = self._pick_col(df, ('简称', '名称'))
            return [
                {
                    'index_code': str(r[code_col]).strip().zfill(6),
                    'name': str(r[name_col]).strip(),
                    'exchange': 'CNI',
                    'source': 'cni',
                }
                for _, r in df.iterrows()
                if str(r[code_col]).strip()
            ]
        except Exception as e:
            self.logger.warning(f'国证指数名录获取失败: {e}')
            return []
