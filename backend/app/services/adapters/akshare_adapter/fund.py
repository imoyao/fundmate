# -*- coding: utf-8 -*-
"""akshare 适配器 —— 基金域：档案、经理、评级、持仓与行业配置。"""

import json
import re
import time
from datetime import date, datetime
from typing import Any, Dict, List, Optional

import requests

from app.services.adapters.akshare_adapter.core import (
    _EM_FUND_RATING_URL,
    _EM_HYPZ_URL,
    _FR_CODE,
    _FR_FIELDS,
    _FR_JA,
    _FR_MIN_RATED,
    _FR_MIN_RECORDS,
    _FR_MS,
    _FR_MS_DELTA,
    _FR_PROBES,
    _FR_SH,
    _FR_STAR_COUNT,
    _FR_ZS,
    _FUND_MANAGER_RETRY,
    _FUND_MANAGER_RETRY_SLEEP,
    _to_float,
    format_report_period,
    holding_basis_of,
    industry_scheme_of,
    parse_report_period,
    report_period_date,
)
from app.services.adapters.contract import UpstreamContractError, assert_columns

# ── 上游列名契约：ak.fund_scale_open_sina（#2543） ──
# 快照取自 2026-10-23 生产 run ``39971621884`` 的报错原文（akshare 抛出的期望列全集）。
# 上游改列名会以「静默空数据」的形态落地（见 fetch_fund_scale docstring），故钉成常量：
# **必填列缺失即抛错**，未知列只告警（上游加列不是漂移，但说明该更新这份快照了）。
FUND_SCALE_REQUIRED_COLUMNS = ('基金代码', '最近总份额', '单位净值')
FUND_SCALE_KNOWN_COLUMNS = (
    '基金代码',
    '基金简称',
    '单位净值',
    '总募集规模',
    '最近总份额',
    '成立日期',
    '基金经理',
    '更新日期',
)


class AkshareFundMixin:
    """见包 docstring：fund 域的取数方法。"""

    # ── 股票列表 ──

    # app/services/adapters/akshare_adapter.py

    def _parse_fund_info_dataframe(self, df, fund_code: str) -> Dict[str, Any]:
        """
        将 ak.fund_info_ths 返回的 DataFrame 解析为结构化字典。
        返回空字典表示解析失败。
        """
        if df is None or df.empty:
            self.logger.warning(f'fund_info_ths 返回空: {fund_code}')
            return {}

        # 列名是 "字段" 和 "值"
        if '字段' not in df.columns or '值' not in df.columns:
            self.logger.warning(f'fund_info_ths 列名异常: {df.columns.tolist()}')
            return {}

        info = dict(zip(df['字段'], df['值']))
        if not info:
            return {}

        result = dict()
        result['fund_type_raw'] = info.get('投资类型', '') or info.get('基金类型', '')
        result['company_name'] = info.get('基金管理人', '')
        result['fund_full_name'] = info.get('基金全称', '')
        raw_date = info.get('成立日期', '')
        if raw_date:
            try:
                result['create_time'] = datetime.strptime(raw_date.strip(), '%Y-%m-%d').date()
            except (ValueError, IndexError):
                self.logger.warning(f'{fund_code} 成立日期解析失败: {raw_date}')
        benchmark = info.get('业绩比较基准', '')
        if benchmark and benchmark != '无':
            result['benchmark'] = benchmark
        manager_names = info.get('基金经理', '')
        if manager_names:
            result['manager_names'] = [n.strip() for n in manager_names.split(',') if n.strip()]
        return result

    # ── 基金列表 ──
    def fetch_fund_list(self) -> List[dict]:
        """
        使用 akshare 官方接口获取全市场公募基金基本信息。
        接口：ak.fund_name_em() 返回所有基金的代码、简称、类型。
        """
        from app.core.akshare_lazy import get_akshare

        ak = get_akshare()

        try:
            # 使用 fund_name_em 替代 fund_em_fund_name（后者在当前版本中不可用）
            df = ak.fund_name_em()
            if df is None or df.empty:
                self.logger.error('akshare fund_name_em 返回空数据')
                return []

            records = []
            for _, row in df.iterrows():
                code = str(row['基金代码']).strip()
                if not code or len(code) != 6 or not code.isdigit():
                    continue
                records.append(
                    {
                        'fund_code': code,
                        'name': row['基金简称'],
                        'fund_type': row.get('基金类型', ''),
                        'company_name': '',  # 该接口不直接提供公司名
                    }
                )
            self.logger.info(f'获取到 {len(records)} 只基金')
            return records
        except Exception as e:
            self.logger.error(f'获取基金列表失败: {e}')
            return []

    def fetch_fund_nav(
        self,
        fund_code: str,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> List[dict]:
        raise NotImplementedError

    def fetch_fund_manager(self, fund_code: str) -> List[dict]:
        """获取指定基金的基金经理，全量数据仅请求一次，失败后静默跳过

        该接口（东财 fund_manager_em）偶发抖动；此前一次失败就把缓存置 None，
        导致本轮后续所有基金都静默返回空（表现为「经理全量同步跑了但一条没进」）。
        故首次拉取做有限重试，只有连续重试均失败才标记为不可用。
        """
        from app.core.akshare_lazy import get_akshare

        ak = get_akshare()

        # 已经请求过（成功或失败），直接使用缓存结果
        if self._fund_manager_fetched:
            df = self._fund_manager_cache
            if df is None or df.empty:
                return []
            # 有缓存数据，按基金代码筛选
            return self._filter_managers(df, fund_code)

        # 第一次请求全量数据（带重试，规避偶发抖动）
        df = None
        for attempt in range(_FUND_MANAGER_RETRY):
            try:
                df = ak.fund_manager_em()
                break
            except Exception as e:  # noqa: BLE001
                if attempt == _FUND_MANAGER_RETRY - 1:
                    self.logger.warning(f'基金经理全量接口不可用: {e}，后续将跳过所有经理同步')
                else:
                    self.logger.warning(f'基金经理全量接口第 {attempt + 1}/{_FUND_MANAGER_RETRY} 次失败: {e}，稍后重试')
                    time.sleep(_FUND_MANAGER_RETRY_SLEEP)

        # 无论成败只拉一次：成功则缓存 df，失败则缓存 None 并跳过本轮后续基金。
        # 缺了这一步会退化为「逐基金重复全量请求」（#1286 回填实测踩坑）。
        self._fund_manager_fetched = True

        if df is None or df.empty:
            if df is not None:
                self.logger.warning('基金经理全量数据为空')
            self._fund_manager_cache = None
            return []

        self._fund_manager_cache = df
        self.logger.info(f'获取到 {len(df)} 条基金经理数据')
        return self._filter_managers(df, fund_code)

    def _filter_managers(self, df, fund_code: str) -> List[dict]:
        """从全量数据中筛选某基金的经理。

        **除姓名/公司外，透传三列规模类字段**（#1970 扩展）：

        ===========================  ==================================  ==========
        源列                目标字段                实测样本
        ===========================  ==================================  ==========
        现任基金资产总规模            ``sum_scale``（亿元）张坤 307.94
        现任基金最佳回报``best_return``（%）           张坤 297.54
        累计从业时间                ``tenure_days``（**单位：天**）    张坤 5125
        ===========================  ==================================  ==========

        **为什么此前填充率是 0%**：本方法当年只回传 ``name`` / ``company`` /
        ``mgr_code``，这三列虽在 DataFrame 里却在此处被丢弃，下游 ``_save_data``
        无从写入 —— **是写入侧的裁剪决策，不是数据源缺失**。

        **三个口径要点（改动前请读完）**：

        1. **规模与回报是「该经理全部在管基金的合计」，不是逐只基金的数字。**
           实测张坤 3 行（005827/110011/118001）的这两列**完全相同**
           （307.94 / 297.54）。故只写到 ``managers`` 单行，
           **禁止**灌进 ``fund_managers``（会造成同经理每基金一行重复同值）。
        2. **「累计从业时间」单位是天**（值域 1~8145），不是年。展示层须换算，
           且**不可用它反推 ``appointment_date``** —— 那会造出假日期。
           故本方法不产出日期，只产出 ``tenure_days``。
        3. 源列缺失 / 非数字时返回 ``None`` 而非 0，交由下游降级「—」。
        """
        try:
            filtered = df[df['现任基金代码'].str.contains(fund_code, na=False)]
            if filtered.empty:
                return []

            managers = []
            seen = set()
            import hashlib

            for _, row in filtered.iterrows():
                name = str(row['姓名'])
                company = str(row.get('所属公司', ''))
                mgr_code = hashlib.sha256(f'{name}_{company}'.encode()).hexdigest()[:12]
                if mgr_code in seen:
                    continue
                seen.add(mgr_code)
                managers.append(
                    {
                        'fund_code': fund_code,
                        'name': name,
                        'mgr_code': mgr_code,
                        'company': company,
                        'sum_scale': self._opt_float(row, '现任基金资产总规模'),
                        'best_return': self._opt_float(row, '现任基金最佳回报'),
                        'tenure_days': self._opt_float(row, '累计从业时间'),
                    }
                )
            return managers
        except Exception as e:
            self.logger.warning(f'筛选基金经理出错: {e}')
            return []

    def fetch_fund_detail(self, fund_code: str) -> Dict[str, Any]:
        """
        获取单只基金的详细信息 (ak.fund_info_ths)
        返回字典，键为 model 字段名，值为解析后的数据。解析失败返回空字典。
        """
        from app.core.akshare_lazy import get_akshare

        ak = get_akshare()

        result = {}
        try:
            df = ak.fund_info_ths(symbol=fund_code)
            if df is None or df.empty:
                self.logger.warning(f'fund_info_ths 返回空: {fund_code}')
                return result

            # 将两列 DataFrame 转换为 dict
            info = dict(zip(df['字段'], df['值']))
            if not info:
                return result

            # 基金类型 -> fund_type_id (先存原始字符串，后续由 Job 映射)
            raw_type = info.get('投资类型', '') or info.get('基金类型', '')
            result['fund_type_raw'] = raw_type

            # 基金管理人 -> company_id (Job 中根据名称查找或创建)
            company_name = info.get('基金管理人', '')
            result['company_name'] = company_name

            # 成立日期 -> create_time
            raw_date = info.get('成立日期', '')
            if raw_date:
                try:
                    result['create_time'] = datetime.strptime(raw_date.strip(), '%Y-%m-%d').date()
                except (ValueError, IndexError):
                    self.logger.warning(f'{fund_code} 成立日期解析失败: {raw_date}')

            # 业绩比较基准 -> benchmark
            benchmark = info.get('业绩比较基准', '')
            if benchmark and benchmark != '无':
                result['benchmark'] = benchmark

            # 风险等级 -> risk_level (字符串转数字)
            risk_str = info.get('风险等级', '')
            if risk_str:
                risk_mapping = {
                    '低风险': 1,
                    '中低风险': 2,
                    '中风险': 3,
                    '中高风险': 4,
                    '高风险': 5,
                }
                for key, val in risk_mapping.items():
                    if key in risk_str:
                        result['risk_level'] = val
                        break

            # 基金全称 -> full_name
            result['fund_full_name'] = info.get('基金全称', '')

            # 管理费率、最高申购费、最高赎回费可作为费率参考
            result['management_fee'] = info.get('管理费', '')  # 字符串 "1.20%"
            result['max_purchase_fee'] = info.get('最高申购费', '')
            result['max_redeem_fee'] = info.get('最高赎回费', '')

            # 基金经理姓名 -> managers (仅姓名，无编码)
            manager_names = info.get('基金经理', '')
            if manager_names:
                result['manager_names'] = [n.strip() for n in manager_names.split('、') if n.strip()]

        except Exception as e:
            self.logger.warning(f'获取基金 {fund_code} 详情失败: {e}')
        return result

    # ── 基金规模 / 近似股票仓位（#1286 数据底座，复用 akshare 现成接口） ──

    def fetch_fund_scale(self) -> List[dict]:
        """全市场开放式基金规模（ak.fund_scale_open_sina）。

        接口仅给「最近总份额」与「单位净值」，不直接给规模列；规模由调用方按
        shares×nav 估算（亿元）。返回 [{fund_code, shares, nav}]。

        **列名契约（#2543）**：先校验上游列覆盖 ``FUND_SCALE_REQUIRED_COLUMNS``
        再逐行取值。上游改列名时，``row.get`` 会静默返回 None → 每行都被
        ``continue`` 跳过 → 返回 ``[]``，与「上游今天没数据」无法区分；2026-10-23
        就是这么红的（生产 run ``39971621884``）。现在改为**当场抛
        ``UpstreamContractError``**，把缺哪些列、现有哪些列一并写进异常。

        **异常不吞**：网络/上游异常原样抛出（与 fetch_fund_rating 同口径），
        不再伪装成「返回空数据」——「空」与「没拿到」必须区分（#1179 同族）。
        """
        from app.core.akshare_lazy import get_akshare

        ak = get_akshare()
        try:
            df = ak.fund_scale_open_sina()
            if df is None or df.empty:
                return []

            assert_columns(
                df.columns,
                required=FUND_SCALE_REQUIRED_COLUMNS,
                known=FUND_SCALE_KNOWN_COLUMNS,
                source='akshare.fund_scale_open_sina',
            )

            out = []
            skipped = 0
            for _, row in df.iterrows():
                code = str(row.get('基金代码', '')).strip()
                if not code or len(code) != 6 or not code.isdigit():
                    skipped += 1
                    continue
                out.append(
                    {
                        'fund_code': code,
                        'shares': self._to_ratio(row.get('最近总份额')),
                        'nav': self._to_ratio(row.get('单位净值')),
                    }
                )

            # 契约已过（列都在）却一行都解析不出 ⇒ 列**语义**变了（如代码列塞进了
            # 带后缀的写法）。这在旧实现里同样表现为静默的 []，故一并显性化。
            if not out and skipped:
                raise UpstreamContractError(
                    'akshare.fund_scale_open_sina 上游列语义漂移：'
                    f'{skipped}/{len(df)} 行的「基金代码」均非 6 位数字，'
                    '契约列名在但取值对不上（上游改了代码列写法？）'
                )

            self.logger.info(f'获取到 {len(out)} 只基金规模数据')
            return out
        except UpstreamContractError:
            # 契约漂移是**要人处理**的信号，不降级、不吞：job 层按上游异常判 failed。
            self.logger.error('获取基金规模失败：上游列名/列语义与契约不符')
            raise
        except Exception as e:
            self.logger.error(f'获取基金规模失败: {e}')
            raise

    # ── 晨星星级评级（#1440，3 年期口径，自写解析） ──

    @staticmethod
    def _parse_rating_star(value) -> Optional[int]:
        """晨星星级：``'' → None``（无评级，货基/新基金常态）；``'1'~'5' → int``。

        越界（``'0'`` / ``'6'`` / 非数字）⇒ **抛错**：这是字段错位或上游结构
        漂移的信号，宁可失败也不把错位列的值当星级落库。
        """
        s = str(value if value is not None else '').strip()
        if s == '':
            return None
        if s in ('1', '2', '3', '4', '5'):
            return int(s)
        raise ValueError(f'晨星评级值越域: {value!r}（期望 "" 或 1~5）')

    @staticmethod
    def _parse_rating_delta(value) -> Optional[int]:
        """晨星评级较上期：``'' → None``；整数且 ``|v| ≤ 4``（星级 1~5，单期理论
        最大变 4；实测仅见 -4~+3）。越界 ⇒ 抛错（同 _parse_rating_star 的理由）。
        """
        s = str(value if value is not None else '').strip()
        if s == '':
            return None
        try:
            v = int(s)
        except ValueError:
            raise ValueError(f'晨星评级 delta 非整数: {value!r}')
        if abs(v) > 4:
            raise ValueError(f'晨星评级 delta 越域: {v}（|v| ≤ 4）')
        return v

    def fetch_fund_rating(self) -> List[dict]:
        """全市场晨星星级评级（东财评级总汇页，#1440，3 年期口径）。

        返回 ``[{fund_code, rating, delta}]``：rating 为 1~5 或 None（无评级）；
        delta 为较上期变化（None=未知）。asof（快照日期）不在这里产出——
        页面无评级生效日字段，由 job 按「rating/delta 变化日」落库。

        单次 HTTP 返回全市场（实测 3.1MB / 18,568 只），不产生逐条外部请求，
        满足 data-strategy.md §4.3.3 全量例外（同 fetch_fund_scale 先例）。

        **结构不符即抛错、不写库**（校验规则全量见 docs/dev/fund-rating-collection.md
        §2.4）：字段数恒等 27、代码 6 位数字、评级值域 1~5、delta |v|≤4、
        5星家数自洽、三探针存在。akshare 黑箱的前车之鉴是「静默错位」——
        所有漂移信号都必须当场响亮，由 job 基类记 failed 并保留上期数据。
        """
        try:
            resp = requests.get(_EM_FUND_RATING_URL, timeout=30)
            resp.raise_for_status()
        except Exception as e:  # noqa: BLE001
            # 网络/5xx：不吞成空列表——「空」与「没拿到」必须区分（#1179 同族）
            self.logger.error(f'晨星评级页请求失败: {e}')
            raise

        m = re.search(r'var\s+fundinfos\s*=\s*"(.*?)";', resp.text or '', re.S)
        if not m:
            raise ValueError('晨星评级页未找到 var fundinfos（上游结构变更？）')

        out: List[dict] = []
        seen = set()
        for raw in m.group(1).strip('|').split('|_'):
            fields = raw.split('|')
            # 校验 1：字段数恒等——27 列位置映射的前提，不等即整体抛错
            if len(fields) != _FR_FIELDS:
                raise ValueError(f'晨星评级记录字段数 {len(fields)} ≠ {_FR_FIELDS}（上游结构漂移）: {raw[:80]!r}')
            code = fields[_FR_CODE].strip()
            # 校验 2：代码形态（前导零保留，如 '000001'）
            if not re.fullmatch(r'[0-9]{6}', code):
                raise ValueError(f'晨星评级记录代码形态异常: {code!r}')
            if code in seen:
                continue  # 重复行先到先得（实测无重复，防御性）
            seen.add(code)
            rating = self._parse_rating_star(fields[_FR_MS])  # 校验 3（值域）
            delta = self._parse_rating_delta(fields[_FR_MS_DELTA])  # 校验 4（|v|≤4）
            # 校验 5：5星评级家数自洽——pos7 == 招商/上海/晨星/济安四家 5 星计数。
            # 实测 18568/18568 成立；不等基本就是字段错位（把别家星级读成了 5 星）。
            star_count = fields[_FR_STAR_COUNT].strip()
            if star_count.isdigit():
                n5 = sum(1 for p in (_FR_ZS, _FR_SH, _FR_MS, _FR_JA) if fields[p].strip() == '5')
                if int(star_count) != n5:
                    raise ValueError(
                        f'{code} 5星评级家数 {star_count} ≠ 四家5星计数 {n5}'
                        f'（招商{fields[_FR_ZS]}/上海{fields[_FR_SH]}/晨星{fields[_FR_MS]}/济安{fields[_FR_JA]}，字段错位信号）'
                    )
            else:
                self.logger.warning(f'{code} 5星评级家数非数字 {star_count!r}，跳过自洽校验')
            out.append({'fund_code': code, 'rating': rating, 'delta': delta})

        # 校验 6：存在性探针（不锁星级值——评级月度会变，固定值会误报）
        missing = [c for c in _FR_PROBES if c not in seen]
        if missing:
            raise ValueError(f'晨星评级探针缺失: {missing}（上游覆盖异常或结构漂移）')

        # 校验 7（等价物）：规模下限告警。设计文档原案为「与上期偏差 >30%」，
        # 但当期值列不存历史计数，改用经验下限——低于即 WARNING 人工复核，不阻断。
        rated = sum(1 for r in out if r['rating'] is not None)
        self.logger.info(f'获取到 {len(out)} 只基金晨星评级（有效 {rated}，覆盖率 {rated / len(out) * 100:.1f}%）')
        if len(out) < _FR_MIN_RECORDS or rated < _FR_MIN_RATED:
            self.logger.warning(
                f'晨星评级规模异常：总记录 {len(out)} / 有效 {rated}，低于经验下限'
                f'（{_FR_MIN_RECORDS}/{_FR_MIN_RATED}），请人工复核上游'
            )
        return out

    def fetch_fund_top_holdings(self, fund_code: str, year: Optional[int] = None) -> Dict[str, Any]:
        """单只基金**最近一期**的持仓明细（ak.fund_portfolio_hold_em / 东财基金档案）。

        返回::

            {
                'fund_code': '110022',
                'report_period': '2026Q2',      # 报告期（版本键）
                'report_date': date(2026, 6, 30),
                'holding_basis': 'full',        # 'full'（半年报/年报）| 'top10'（季报）
                'holdings': [
                    {'stock_code', 'stock_name', 'ratio'（占净值比例 %）,
                     'shares'（万股）, 'market_value'（万元）, 'rank'},
                    ...
                ],
            }

        抓不到（无持仓数据 / 解析失败）返回 ``{}`` —— **不是空列表**，语义是「无源数据」，
        调用方据此跳过并保留原值，避免用 0 覆盖掉已有数据。

        两处必须显式处理的坑（#870 打点实测，akshare 1.18.91）：

        1. **``date`` 参数在上游被硬编码为 ``"2024"``**（akshare 源码
           ``fund_portfolio_hold_em(symbol, date: str = "2024")``，两年未更新）。不传参就
           静默拿到两年前的旧数据。且接口按**报告年份**查询，1 月时当年报告尚未披露，
           故当年取空时回退上一年。
        2. **返回的 DataFrame 是按报告期升序拼接的多期明细**（akshare 内部
           ``pd.concat([temp_df, big_df])`` 逐期前插，把每期都挤到已累积数据之前），
           因此 ``df.head(10)`` 命中的是**最老一期**而非最新。此处按 ``季度`` 列显式分组
           取 ``max()``，不依赖行序。
        """
        from app.core.akshare_lazy import get_akshare

        ak = get_akshare()
        current_year = year or datetime.now().year
        for probe_year in (current_year, current_year - 1):
            try:
                df = ak.fund_portfolio_hold_em(symbol=fund_code, date=str(probe_year))
            except Exception as e:  # noqa: BLE001
                self.logger.warning(f'基金 {fund_code} 持仓抓取失败（{probe_year}）: {e}')
                continue
            parsed = self._parse_fund_holdings_df(df, fund_code)
            if parsed:
                return parsed
        return {}

    @staticmethod
    def _parse_fund_holdings_df(df, fund_code: str) -> Dict[str, Any]:
        """把 akshare 的多期持仓 DataFrame 收敛为「最近一期」明细（见上方法说明第 2 点）。"""
        if df is None or getattr(df, 'empty', True) or '季度' not in df.columns:
            return {}

        grouped: Dict[tuple, List[Any]] = {}
        for _, row in df.iterrows():
            period = parse_report_period(row.get('季度'))
            if period is None:
                continue
            grouped.setdefault(period, []).append(row)
        if not grouped:
            return {}

        latest = max(grouped)  # (year, quarter) 元组比较即「最近一期」
        holdings = []
        for rank, row in enumerate(grouped[latest], start=1):
            stock_code = str(row.get('股票代码', '') or '').strip()
            if not stock_code:
                continue
            holdings.append(
                {
                    # 港股代码是 5 位（如 '00700'）、A 股 6 位，统一原样保留，不做补零
                    'stock_code': stock_code,
                    'stock_name': str(row.get('股票名称', '') or '').strip(),
                    'ratio': _to_float(row.get('占净值比例')),
                    'shares': _to_float(row.get('持股数')),
                    'market_value': _to_float(row.get('持仓市值')),
                    'rank': rank,
                }
            )
        if not holdings:
            return {}
        return {
            'fund_code': fund_code,
            'report_period': format_report_period(latest),
            'report_date': report_period_date(latest),
            'holding_basis': holding_basis_of(latest[1]),
            'holdings': holdings,
        }

    def fetch_fund_industry_allocation(self, fund_code: str, year: Optional[int] = None) -> Dict[str, Any]:
        """单只基金**最近一期**的行业配置（东财 api.fund.eastmoney.com/f10/HYPZ/）。

        返回::

            {
                'fund_code': '110022',
                'report_period': '2026Q2',
                'report_date': date(2026, 6, 30),
                'items': [{'industry_code', 'industry_name', 'scheme', 'ratio'}, ...],
            }

        抓不到返回 ``{}``。与持仓明细一样，当年取空时回退上一年。

        **为什么不用 akshare 的 ``fund_portfolio_industry_allocation_em``**：该封装把列名
        硬编码成固定 17 项，遇到无数据的基金（QDII 实测 ``QuarterInfos`` 恒为空）会在
        ``pd.DataFrame([])`` 上抛 ``Length mismatch: Expected axis has 1 elements, new values
        have 17``——**空数据被当成异常抛掉**。此处直读 JSON，空数据即空结果。

        *对行业穿透的意义*：证监会要求季报**也**披露行业分类比例（个股只要求前十大），
        实测 Q1 亦有完整行业行，故**行业层在任何报告期都不失真**，只有个股层受季报限制。

        另注：响应里的 ``市值`` 字段单位不统一（实测同库并存 1e9 与 1e5 两个量级），
        因此**只取 ``占净值比例``**，不落市值。
        """
        current_year = year or datetime.now().year
        for probe_year in (current_year, current_year - 1):
            payload = self._fetch_em_industry_payload(fund_code, probe_year)
            parsed = self._parse_em_industry_payload(payload, fund_code)
            if parsed:
                return parsed
        return {}

    def _fetch_em_industry_payload(self, fund_code: str, year: int) -> Optional[dict]:
        """请求东财行业配置端点。响应是 ``callback({...})``，剥壳后即为标准 JSON。"""
        import requests

        try:
            resp = requests.get(
                _EM_HYPZ_URL,
                params={'fundCode': fund_code, 'year': str(year), 'callback': 'callback'},
                # 进程内 core/requests_patch 已全局注入东财浏览器头 + nid cookie + 重试，故只补 Referer
                headers={'Referer': 'https://fundf10.eastmoney.com/'},
                timeout=20,
            )
            resp.raise_for_status()
        except Exception as e:  # noqa: BLE001
            self.logger.warning(f'基金 {fund_code} 行业配置请求失败（{year}）: {e}')
            return None

        text = resp.text or ''
        start, end = text.find('('), text.rfind(')')
        body = text[start + 1 : end] if 0 <= start < end else text
        try:
            return json.loads(body)
        except (TypeError, ValueError) as e:
            self.logger.warning(f'基金 {fund_code} 行业配置 JSON 解析失败（{year}）: {e}')
            return None

    @staticmethod
    def _latest_hypz_quarter(quarters) -> Optional[tuple]:
        """在 ``QuarterInfos`` 中挑出最新有效一期：返回 ``((year, quarter), 载荷)``。

        无效条目（非 dict / 季度解析不出 / JZRQ 缺失）一律跳过；没有有效条目返回 ``None``。
        """
        grouped: Dict[tuple, dict] = {}
        for quarter in quarters:
            if not isinstance(quarter, dict):
                continue
            jzrq = str(quarter.get('JZRQ') or '').strip()
            try:
                quarter_num = int(str(quarter.get('Quarter') or '').strip())
            except (TypeError, ValueError):
                continue
            if len(jzrq) >= 4 and jzrq[:4].isdigit() and 1 <= quarter_num <= 4:
                grouped[(int(jzrq[:4]), quarter_num)] = quarter
        if not grouped:
            return None
        latest = max(grouped)
        return latest, grouped[latest]

    @staticmethod
    def _hypz_items(quarter: dict) -> List[dict]:
        """把一期行业配置载荷收敛为条目列表（代码/名称/体系/占比），空行跳过。"""
        items = []
        for info in quarter.get('HYPZInfo') or []:
            if not isinstance(info, dict):
                continue
            industry_code = str(info.get('HYDM') or '').strip()
            industry_name = str(info.get('HYMC') or '').strip()
            if not industry_code and not industry_name:
                continue
            items.append(
                {
                    'industry_code': industry_code,
                    'industry_name': industry_name,
                    'scheme': industry_scheme_of(industry_code),
                    'ratio': _to_float(info.get('ZJZBL')),
                }
            )
        return items

    @staticmethod
    def _parse_em_industry_payload(payload, fund_code: str) -> Dict[str, Any]:
        """把 HYPZ 响应收敛为「最近一期」行业条目（按 ``Quarter`` + ``JZRQ`` 定版本）。"""
        if not isinstance(payload, dict):
            return {}
        data = payload.get('Data') or {}
        latest_quarter = AkshareFundMixin._latest_hypz_quarter(data.get('QuarterInfos') or [])
        if latest_quarter is None:
            return {}

        latest, quarter = latest_quarter
        items = AkshareFundMixin._hypz_items(quarter)
        if not items:
            return {}
        try:
            report_date = date.fromisoformat(str(quarter.get('JZRQ') or '').strip())
        except ValueError:
            report_date = report_period_date(latest)
        return {
            'fund_code': fund_code,
            'report_period': format_report_period(latest),
            'report_date': report_date,
            'items': items,
        }
