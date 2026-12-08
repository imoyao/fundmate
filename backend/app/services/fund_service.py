# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/7/4 9:58
# File : fund_service.py
# backend/app/services/fund_service.py

import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from decimal import Decimal
from typing import Any, Callable, Dict, List, Optional

from loguru import logger
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core import database  # 晚绑定：属性在调用时解析，勿改成 from-import（#1608）
from app.core.money import Money
from app.domains.funds.models import (
    AdvisorAdjustHistory,
    AdvisorHolding,
    AdvisorIndustryAlloc,
    AdvisorPortfolio,
    DailyWorth,
    FeeRatio,
    Fund,
    MoneyFundDailyWorth,
    PurchaseRule,
    RedeemRule,
)
from app.domains.positions.models import Position
from app.domains.transactions.dates import confirm_day_expr, txn_day
from app.domains.transactions.models import Transaction
from app.services.adapters.xalpha_adapter import XalphaAdapter, validate_redemption_schedule


def _dedupe_rows_by(rows: List[Any], key_of: Callable[[Any], tuple]) -> List[Any]:
    """按 ``key_of`` 折叠重复行，保留首次出现（入参顺序即输出顺序）。

    ## 为什么需要它

    ``fee_ratios`` 表**没有任何索引，也没有唯一约束**（2026-10-17 实测该表在
    ``sqlite_master`` 里的索引集为空），而库里存在一次整表复制留下的
    **逐字相同**副本行：重复对的 ``rate`` / ``currency`` / ``created_at`` /
    ``updated_at`` 全同，3410/3412 只基金的每一档都带一份副本。

    读取侧按行拼「赎回费率分布」时不去重，用户看到的就是**每一档出现两次、
    份额数一模一样**（已实测复现）。写入侧两个入口（``sync_fund_fees`` 与
    ``fund_detail_enrich_job._save_single_fee``）都带查重，所以这不是反复同步
    造成的，而是历史一次性复制的存量——读侧必须能自愈，否则存量清理前一直脏。

    ## 只折叠完全相同的行

    同一区间出现**不同**费率是真实歧义（不同份额类别混在同一个 ``fund_code``，
    如 000513 的 0~7 天既有 1.5% 又有 0.75%），那不是重复行——不在这里替用户
    选一个费率，留给数据侧确认。
    """
    seen: set = set()
    out: List[Any] = []
    for row in rows:
        key = key_of(row)
        if key in seen:
            continue
        seen.add(key)
        out.append(row)
    return out


class FundService:
    """基金领域服务：净值获取、搜索、费率查询、赎回费估算"""

    # ─── 币种推导 ─────────────────────────────────

    # 基金名称/全称中的外币份额特征 → ISO 4217 币种。
    # 东财/同花顺接口均无干净的币种字段（2026-08-10 实证：pingzhongdata / jjfl / f10
    # 基本资料页 / fund_info_ths 均不含），故按基金份额名称特征推导：
    # 境内基金恒为人民币，仅 QDII 等外币份额（如"美元现汇/现钞"）为外币。
    # "人民币"必须排最前：部分 QDII 名称同时含"美元"与"人民币"
    # （如"中银美元债债券(QDII)人民币A"，实为人民币份额），优先匹配人民币。
    _CURRENCY_MARKERS = (
        ('人民币', 'CNY'),
        ('美元', 'USD'),
        ('港币', 'HKD'),
        ('港元', 'HKD'),
        ('日元', 'JPY'),
        ('欧元', 'EUR'),
        ('英镑', 'GBP'),
    )

    @staticmethod
    def infer_fund_currency(full_name: str = '', name: str = '') -> str:
        """根据基金全称/简称推导计费币种，无外币特征时默认 CNY。

        数据源无结构化币种字段，只能按名称特征推导：QDII 外币份额通常以
        "美元现汇/美元现钞/港币"等字样标注；含"人民币"或全无外币字样 → CNY。
        """
        text = f'{full_name} {name}'
        if not text.strip():
            return 'CNY'
        for marker, currency in FundService._CURRENCY_MARKERS:
            if marker in text:
                return currency
        return 'CNY'

    # ─── 净值获取 ─────────────────────────────────

    @staticmethod
    def _fetch_one_nav(fund_code: str, target_date: date) -> Optional[Decimal]:
        adapter = XalphaAdapter()
        result = adapter.fetch_fund_nav_by_date(fund_code, target_date)
        return Decimal(str(result)) if result is not None else None

    @staticmethod
    def _persist_navs(nav_map: Dict[str, Decimal], target_date: date) -> None:
        with database.get_session() as db:
            try:
                for code, nav_val in nav_map.items():
                    existing = (
                        db.query(DailyWorth)
                        .filter(DailyWorth.fund_code == code, DailyWorth.date == target_date)
                        .first()
                    )
                    if existing:
                        existing.unit_nav = nav_val
                        existing.acc_nav = nav_val
                    else:
                        db.add(DailyWorth(fund_code=code, date=target_date, unit_nav=nav_val, acc_nav=nav_val))
                db.commit()
                logger.info(f'净值持久化成功: {len(nav_map)} 条记录')
            except Exception:
                db.rollback()
                logger.exception('净值持久化失败')
                raise

    @staticmethod
    def get_fund_nav_map(db: Session, symbols: List[str], target_date: date) -> Dict[str, Decimal]:
        """批量获取基金单位净值，优先库内，缺失时实时拉取并持久化"""
        nav_records = (
            db.query(DailyWorth.fund_code, DailyWorth.unit_nav)
            .filter(DailyWorth.fund_code.in_(symbols), DailyWorth.date == target_date)
            .all()
        )
        nav_map: Dict[str, Decimal] = {code: Decimal(str(nav)) for code, nav in nav_records if nav and nav > 0}

        missing = [s for s in symbols if s not in nav_map]
        if not missing:
            return nav_map

        logger.info(f'数据库净值缺失，实时拉取: {missing}')
        fetched: Dict[str, Decimal] = {}
        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = {executor.submit(FundService._fetch_one_nav, code, target_date): code for code in missing}
            for future in as_completed(futures):
                code = futures[future]
                try:
                    val = future.result()
                    if val and val > 0:
                        fetched[code] = val
                except Exception as e:
                    logger.warning(f'实时拉取 {code} 净值失败: {e}')

        if fetched:
            FundService._persist_navs(fetched, target_date)
        nav_map.update(fetched)
        return nav_map

    # ─── 基金搜索 ─────────────────────────────────

    # 外部基金列表缓存（进程级，基金列表极少变动）：避免每次搜索都打 akshare。
    # #2218 起这个 dict 同时承载三份状态——成功缓存（ts/data）与失败负缓存（fail_ts）：
    # 整体 monkeypatch 该 dict 即重置全部状态，测试靠这一点做冷缓存隔离
    # （tests/services/test_fund_search_fallback.py 的 _fresh_cache）。
    _FUND_NAME_EM_CACHE: dict = {'ts': 0.0, 'data': None, 'fail_ts': 0.0}
    _FUND_NAME_EM_TTL = 86400
    # 失败负缓存 TTL（#2218）：fetch 异常 / 空结果后该窗口内不再打外部源。
    # 为什么不是更长：这是「源故障」的短歇，不是内容变化的长周期——300s 后自动重试，
    # 成功即恢复 24h 正常缓存，避免外部源抖动被记成永久拒绝。
    _FUND_NAME_EM_FAIL_TTL = 300

    # 单飞锁（#2218）：**按缓存 key 各一把**，_FUND_LIST_LOCKS_GUARD 只护字典的建锁动作，
    # 不参与业务等待。按 key 而非全局一把的原因：未来若有第二类外部列表缓存，
    # 不该被基金列表的慢拉取（3MB / 14s）连带堵住。当前只有一把 key（fund_name_em）。
    _FUND_LIST_LOCKS: Dict[str, Any] = {}
    _FUND_LIST_LOCKS_GUARD = threading.Lock()

    @classmethod
    def _fund_list_lock(cls, key: str) -> Any:
        """按缓存 key 取单飞锁（懒建；元锁内不许做任何耗时操作）。"""
        with cls._FUND_LIST_LOCKS_GUARD:
            return cls._FUND_LIST_LOCKS.setdefault(key, threading.Lock())

    @classmethod
    def _external_fund_list(cls) -> Optional[List[Dict[str, Any]]]:
        """进程级外部基金列表获取：24h 成功缓存 + 同 key 单飞 + 失败负缓存（#2218）。

        返回 None = 本次不打外部源（负缓存期内）或外部源打不通；调用方按「无外部数据」
        处理，本地结果照常返回（单源失败不阻断的整体语义不变）。

        单飞（为什么必须有）：原 24h 缓存**无并发保护**——日志实证 21:12:59 首拉
        3MB/14s 尚未返回，21:13:10 第二个搜索请求又发起一次全量拉取。现在同 key 并发
        只有一个线程真正执行 fetch，其余等锁后 double-check 复用已填好的缓存。

        负缓存（为什么必须有）：AkshareAdapter.fetch_fund_list **内部吞异常返回 []**
        （见适配器实现），所以「失败」的主信号就是「空」——异常与空结果统一记
        fail_ts。不记短窗的话，外部源故障期间每个本地零命中的搜索都会各打一次 3MB 拉取。
        """
        cache = cls._FUND_NAME_EM_CACHE
        now = time.time()
        if cache.get('data') is not None and now - cache.get('ts', 0.0) <= cls._FUND_NAME_EM_TTL:
            return cache['data']

        with cls._fund_list_lock('fund_name_em'):
            # double-check：拿锁前可能已有并发线程填好缓存（单飞的关键一步）
            now = time.time()
            if cache.get('data') is not None and now - cache.get('ts', 0.0) <= cls._FUND_NAME_EM_TTL:
                return cache['data']
            fail_ts = cache.get('fail_ts', 0.0)
            if fail_ts and now - fail_ts < cls._FUND_NAME_EM_FAIL_TTL:
                # 负缓存期内：不再打外部源（失败原因已记录过一次，不逐请求刷屏）
                return None
            try:
                # #1363 修复：此前误拼 AKShareAdapter → ImportError 被 except 静默吞掉，
                # 外部兜底自引入起从未生效。类名以 orchestrator 注册处（AkshareAdapter）为准。
                from app.services.adapters.akshare_adapter import AkshareAdapter

                fetched = AkshareAdapter().fetch_fund_list()
            except Exception as e:  # 外部源任何异常只降级不阻断（与聚合搜索同语义）
                cache['fail_ts'] = time.time()
                logger.warning(f'基金搜索外部兜底失败: {e}（负缓存 {cls._FUND_NAME_EM_FAIL_TTL}s）')
                return None
            if not fetched:
                # 空结果 = 失败（适配器内部已把异常转成 []），同样记负缓存
                cache['fail_ts'] = time.time()
                logger.warning(f'基金搜索外部兜底返回空列表（负缓存 {cls._FUND_NAME_EM_FAIL_TTL}s）')
                return None
            cache['data'] = fetched
            cache['ts'] = time.time()
            cache['fail_ts'] = 0.0
            return fetched

    # 货基名称兜底词（仅在 fund_type_id 缺失时使用）。
    # 注意：单用「现金」过宽（存在「现金流」等非货基产品），故只收「货币」及
    # 明确的现金管理产品词。
    _CASH_LIKE_NAME_KEYWORDS = ('货币', '现金宝', '现金添利', '现金增利', '现金管家')

    @staticmethod
    def _judge_money_fund(
        fund_type_id: Optional[int],
        name: str,
        has_daily_worth: bool,
    ) -> Optional[bool]:
        """判定基金是否为货币基金，返回**三态** True / False / None（未知）。

        为什么不能只靠 `fund_type_id == 6`：本地库 fund_type_id 标注极不完整
        （23904/26938 为空，占 88.7%），仅按该字段判定会把约 691 条真货基误判为
        非货基——典型如 `026029 银河水星现金添利货币`（券商渠道现金管理产品，
        证券账户「活期+」的真实绑定标的），导致用户搜不到、绑不上。

        判据优先级（强 → 弱）：
          1. fund_type_id == 6                     → True（权威标注）
          2. money_fund_daily_worth 有万份收益记录  → True（有万份收益必为货基，
             且意味着收益计算口径可复用，是最可靠的实测判据）
          3. fund_type_id 非空且 != 6               → False（明确非货基）
          4. 类型缺失 + 名称命中货基词              → True（名称兜底）
          5. 其余                                    → None（未知）

        返回 None 而非 False 的意义：区分「明确不是」与「尚不清楚」，
        使前端「全量展示 + 选择时限制」时不误杀类型缺失的候选。
        """
        if fund_type_id == 6:
            return True
        if has_daily_worth:
            return True
        if fund_type_id is not None:
            return False
        name = name or ''
        if any(k in name for k in FundService._CASH_LIKE_NAME_KEYWORDS):
            return True
        return None

    # 货基渠道分类代码前缀（启发式，akshare/xalpha 无 market/上市字段，见 #1154）。
    # 场内货币ETF（511/519/159）属投资范畴，不纳入现金类；券商渠道现金管理（026/970）
    # 仅证券账户可绑；其余为场外货基，仅基金平台账户可绑。
    EXCHANGE_TRADED_MF_PREFIXES = ('511', '519', '159')
    BROKER_CHANNEL_MF_PREFIXES = ('026', '970')

    @staticmethod
    def _classify_money_fund_channel(fund_code: Optional[str]) -> str:
        """按代码前缀启发式判定货基渠道类别（#1154，方案 B）。

        akshare/xalpha 不提供 market/上市字段，只能靠代码前缀：
          - 'exchange_traded'：场内货币ETF（511/519/159），属投资范畴，不纳入现金类
          - 'broker_channel'：券商渠道现金管理产品（026/970）
          - 'off_exchange'：其余场外货基
        """
        if not fund_code:
            return 'off_exchange'
        prefix = fund_code[:3]
        if prefix in FundService.EXCHANGE_TRADED_MF_PREFIXES:
            return 'exchange_traded'
        if prefix in FundService.BROKER_CHANNEL_MF_PREFIXES:
            return 'broker_channel'
        return 'off_exchange'

    @staticmethod
    def search_funds(
        db: Session,
        keyword: str,
        *,
        external_gate: Optional[Callable[[], bool]] = None,
    ) -> List[Dict[str, Any]]:
        """模糊搜索基金（代码/名称/拼音）。

        本地 Fund 表优先；若本地完全无命中，追加 akshare fund_name_em 外部兜底，
        覆盖本地库尚未同步的基金（如用户持有的货基），使其也能按名称搜到（#交互修复）。
        返回项含 is_money_fund，为**三态** True/False/None，供前端筛选货基
        （判定细节见 FundService._judge_money_fund）。

        Args:
            external_gate: 外部兜底的准入判定（#2218），**延迟求值**——仅在本地零命中、
                即将打外部源时才调用一次，返回 False 则跳过兜底。聚合搜索
                （asset_search._search_funds）传入「其它本地源已有命中即跳过」的判据；
                缺省 None = 总是尝试兜底，即 /api/funds/search/ 端点的原有语义——
                真正的基金名检索是兜底的设计目的，不许被条件跳过误杀。
        """
        keyword = (keyword or '').strip()
        if not keyword:
            return []

        funds = (
            db.query(Fund)
            .filter(
                Fund.fund_code.ilike(f'%{keyword}%')
                | Fund.name.ilike(f'%{keyword}%')
                | Fund.pinyin_abbr.ilike(f'%{keyword}%')
            )
            .limit(20)
            .all()
        )
        results = []
        seen = set()
        # 批量取「有万份收益记录」的基金代码：一次查询，避免逐条 N+1。
        # money_fund_daily_worth 有记录 ⇒ 该基金按货基口径同步 ⇒ 必为货基，
        # 这是比残缺的 fund_type_id 更可靠的实测判据（详见 _judge_money_fund）。
        worth_codes = set()
        if funds:
            worth_codes = {
                row[0]
                for row in db.query(MoneyFundDailyWorth.fund_code)
                .filter(MoneyFundDailyWorth.fund_code.in_([f.fund_code for f in funds]))
                .distinct()
                .all()
            }
        for f in funds:
            # 查询该基金第一条申购费率记录
            rate_record = (
                db.query(FeeRatio).filter(FeeRatio.fund_code == f.fund_code, FeeRatio.fee_type == 'purchase').first()
            )
            default_rate = 0.015
            rate = float(rate_record.rate) if rate_record and rate_record.rate is not None else default_rate
            results.append(
                {
                    'code': f.fund_code,
                    'name': f.name,
                    'type': 'fund',
                    'subscription_rate': rate,
                    # 货基识别字段（2026-08-14 补，2026-08-29 升级为三态）：
                    # 前端无法从代码段识别货基（000198 余额宝等 000 开头会被当普通基金建仓，
                    # 违背统一流水式口径），由后端权威判定。
                    # 三态 True/False/None：None = 类型未知，供前端「全量展示 + 选择时限制」，
                    # 避免 fund_type_id 缺失的货基（如 026029 银河水星现金添利货币）被误杀。
                    'fund_type_id': f.fund_type_id,
                    'is_money_fund': FundService._judge_money_fund(f.fund_type_id, f.name, f.fund_code in worth_codes),
                }
            )
            seen.add(f.fund_code)

        # 外部兜底：本地完全无命中时，用 akshare fund_name_em 补全（覆盖未同步基金）。
        # external_gate（#2218）：聚合搜索传入「其它本地源已有命中即跳过」判据，
        # 免掉 3MB/14s 的全量拉取；缺省 None 仍总是尝试兜底（纯基金名检索是设计目的）。
        # 单飞 / 失败负缓存收在 _external_fund_list 内（#2218）。
        if not results and (external_gate is None or external_gate()):
            external = FundService._external_fund_list()
            if external:
                try:
                    kw = keyword.lower()
                    for item in external:
                        code = item.get('fund_code')
                        if not code or code in seen:
                            continue
                        name = item.get('name') or ''
                        if kw not in (code + name).lower():
                            continue
                        seen.add(code)
                        # 外部兜底同样走三态：fund_type 明确时以其为准，缺失时退到名称兜底
                        # （外部基金尚未同步万份收益，has_daily_worth 传 False）。
                        ext_type = item.get('fund_type')
                        if ext_type == '货币型':
                            ext_is_money_fund: Optional[bool] = True
                        elif ext_type:
                            ext_is_money_fund = False
                        else:
                            ext_is_money_fund = FundService._judge_money_fund(None, name, False)
                        results.append(
                            {
                                'code': code,
                                'name': name,
                                'type': 'fund',
                                'subscription_rate': 0.0,
                                'fund_type_id': None,
                                'is_money_fund': ext_is_money_fund,
                            }
                        )
                        if len(results) >= 20:
                            break
                except Exception as e:  # 外部结果解析失败同样不阻塞本地结果
                    logger.warning(f'基金搜索外部兜底失败: {e}')

        return results

    # ─── 基金费率规则查询 ───────────────────────

    @staticmethod
    def get_fund_fee_rates(db: Session, fund_code: str) -> Optional[Dict[str, Any]]:
        """获取指定基金的申购/赎回费率结构"""
        fund = db.query(Fund).filter(Fund.fund_code == fund_code).first()
        if not fund:
            return None

        # 申购费率
        purchase_rates = []
        purchase_rows = (
            db.query(FeeRatio, PurchaseRule)
            .join(PurchaseRule, FeeRatio.purchase_rule_id == PurchaseRule.id)
            .filter(FeeRatio.fund_code == fund_code, FeeRatio.fee_type == 'purchase')
            .all()
        )
        for ratio, rule in purchase_rows:
            try:
                rate_val = float(ratio.rate) if ratio.rate is not None else 0.0
            except (ValueError, TypeError):
                rate_val = 0.0
            purchase_rates.append(
                {
                    'start_quota': Money.cents_to_yuan(rule.start_quota),
                    'end_quota': Money.cents_to_yuan(rule.end_quota) if rule.end_quota else None,
                    'rate': rate_val,
                    # 固定金额档（分→元）：与 rate 互斥（ FeeRatio.fee_amount ）。
                    # 转换补差费按阶梯试算时需要区分「比例档 / 固定档」，否则固定档会被
                    # 当成 0 费率静默算丢费用（基金转换设计 §4.2）。
                    'fee_amount': Money.cents_to_yuan(ratio.fee_amount) if ratio.fee_amount else None,
                }
            )

        # 赎回费率
        redeem_rates = []
        redeem_rows = (
            db.query(FeeRatio, RedeemRule)
            .join(RedeemRule, FeeRatio.redeem_rule_id == RedeemRule.id)
            .filter(FeeRatio.fund_code == fund_code, FeeRatio.fee_type == 'redeem')
            .all()
        )
        # 折叠逐字相同的副本行（存量一次性复制所致），否则同一档会返回两条
        redeem_rows = _dedupe_rows_by(
            redeem_rows,
            lambda pair: (pair[1].start_day, pair[1].end_day, float(pair[0].rate or 0)),
        )
        for ratio, rule in redeem_rows:
            try:
                rate_val = float(ratio.rate) if ratio.rate is not None else 0.0
            except (ValueError, TypeError):
                rate_val = 0.0
            redeem_rates.append(
                {
                    'start_day': rule.start_day,
                    'end_day': rule.end_day,
                    'rate': rate_val,
                }
            )

        return {
            'fund_code': fund_code,
            'currency': FundService.infer_fund_currency(full_name=fund.full_name, name=fund.name),
            'purchase': purchase_rates,
            'redeem': redeem_rates,
        }

    # ─── 赎回费估算 ──────────────────────────────

    @staticmethod
    def estimate_redeem_fee(
        db: Session,
        position_id: int,
        sell_date: date,
        sell_shares: Optional[float] = None,
        family_id: int = 1,
    ) -> Dict[str, Any]:
        """
        预估赎回费用及费率分布（FIFO）。
        当 sell_shares 为 None 或 <=0 时，仅返回持有分布，不返回卖出分布。
        """
        position = db.query(Position).filter_by(id=position_id, family_id=family_id).first()
        if not position or position.asset_type != 'fund':
            raise ValueError('无效持仓或非基金')

        fund_code = position.symbol

        # 获取赎回费率规则
        redeem_rules = (
            db.query(RedeemRule.start_day, RedeemRule.end_day, FeeRatio.rate)
            .select_from(FeeRatio)
            .join(RedeemRule, FeeRatio.redeem_rule_id == RedeemRule.id)
            .filter(FeeRatio.fund_code == fund_code, FeeRatio.fee_type == 'redeem')
            .order_by(RedeemRule.start_day.asc())
            .all()
        )
        if not redeem_rules:
            raise ValueError('该基金暂无赎回费率规则')

        # 折叠逐字相同的副本行：fee_ratios 无唯一约束，存量里每档都带一份副本，
        # 不去重则 hold_details / sell_details 每档输出两次（用户可见的表格重复）。
        # 只折叠 (区间, 费率) 完全一致的；区间相同费率不同的属真实歧义，保留原样。
        redeem_rules = _dedupe_rows_by(redeem_rules, lambda r: (r.start_day, r.end_day, float(r.rate)))

        # 获取买入记录（FIFO），限本家庭。按**归属日**排序：NULL 的 confirm_date 在 SQLite 排最前
        buy_txns = (
            db.query(Transaction)
            .filter(
                Transaction.position_id == position_id,
                Transaction.txn_type == 'buy',
                Transaction.family_id == family_id,
            )
            .order_by(confirm_day_expr().asc())
            .all()
        )
        if not buy_txns:
            raise ValueError('该持仓无历史买入记录')

        total_hold = Money.min_unit_to_shares(position.quantity)
        total_bought = sum(Money.min_unit_to_shares(t.quantity) for t in buy_txns)

        # 内部函数：按目标份额计算分布和费用
        def _calc(target: float) -> tuple[float, Dict[str, float]]:
            remaining = target
            fee_total = 0.0
            dist: Dict[str, float] = {f'{float(r.rate):.6f}': 0.0 for r in redeem_rules}
            dist.setdefault('0.000000', 0.0)
            for txn in buy_txns:
                if remaining <= 0:
                    break
                shares = Money.min_unit_to_shares(txn.quantity)
                deduct = min(remaining, shares)
                price = Money.price_units_to_yuan(txn.price)
                # 归属日：只看 confirm_date 会整批跳过「只有交易日」的批次（少算费 + FIFO 错位）
                if (lot_day := txn_day(txn)) is None:
                    continue
                days = (sell_date - lot_day).days
                matched = 0.0
                for rule in redeem_rules:
                    if days >= rule.start_day:
                        if rule.end_day is None or days < rule.end_day:
                            matched = float(rule.rate)
                            break
                fee_total += deduct * price * matched
                dist[f'{matched:.6f}'] += deduct
                remaining -= deduct
            if remaining > 1e-8:
                raise ValueError('持仓份额不足，无法卖出指定数量')
            return fee_total, dist

        # 计算全仓持有分布（基于实际买入份额，避免份额不足错误）
        hold_target = min(total_hold, total_bought)  # 取实际可计算的份额
        _, hold_dist = _calc(hold_target)

        hold_details = []
        for rule in redeem_rules:
            key = f'{float(rule.rate):.6f}'
            hold_shares = hold_dist.get(key, 0.0)
            label = f'{rule.start_day}~{rule.end_day}天(不含)' if rule.end_day else f'≥{rule.start_day}天'
            hold_details.append(
                {
                    'range': label,
                    'shares': round(hold_shares, 4),
                    'rate': float(rule.rate),
                }
            )

        # 卖出分布及费用：仅在指定份额时计算
        sell_details = None
        total_fee = 0.0
        if sell_shares is not None and sell_shares > 0:
            if sell_shares > total_hold:
                raise ValueError(f'持仓份额不足：持有 {total_hold} 份，无法卖出 {sell_shares} 份')
            fee, sell_dist = _calc(sell_shares)
            total_fee = round(fee, 2)
            sell_details = []
            for rule in redeem_rules:
                key = f'{float(rule.rate):.6f}'
                shares = sell_dist.get(key, 0.0)
                label = f'{rule.start_day}~{rule.end_day}天(不含)' if rule.end_day else f'≥{rule.start_day}天'
                sell_details.append(
                    {
                        'range': label,
                        'shares': round(shares, 4),
                        'rate': float(rule.rate),
                    }
                )
        else:
            # 没有指定份额，费用不适用，但可以返回全仓费用作为参考
            total_fee = round(_calc(hold_target)[0], 2)

        return {
            'total_fee': total_fee,
            'holdings': hold_details,
            'sell': sell_details,
        }

    # ─── 费率落库（申购 / 赎回共用，两个写入入口都走这里） ─────────────

    @staticmethod
    def _get_or_create_purchase_rule(db: Session, start_quota=0, end_quota=None) -> PurchaseRule:
        # filter_by(end_quota=None) 生成 `end_quota IS NULL`，正是「无上限」语义
        rule = db.query(PurchaseRule).filter_by(start_quota=start_quota, end_quota=end_quota).first()
        if not rule:
            rule = PurchaseRule(start_quota=start_quota, end_quota=end_quota)
            db.add(rule)
            db.flush()
        return rule

    @staticmethod
    def _get_or_create_redeem_rule(db: Session, start_day: int, end_day: Optional[int] = None) -> RedeemRule:
        rule = db.query(RedeemRule).filter(RedeemRule.start_day == start_day, RedeemRule.end_day == end_day).first()
        if not rule:
            rule = RedeemRule(start_day=start_day, end_day=end_day)
            db.add(rule)
            db.flush()
        return rule

    @staticmethod
    def _upsert_fee_ratio(
        db: Session,
        fund_code: str,
        fee_type: str,
        rate_percent,
        currency: str = 'CNY',
        purchase_rule_id: Optional[int] = None,
        redeem_rule_id: Optional[int] = None,
    ) -> str:
        """写入或更新一条费率，返回 ``inserted`` / ``updated`` / ``unchanged``。

        ## 为什么必须是 upsert

        旧写法是「查不到才插」，于是**上游改了费率、库里错了的费率就永不自愈**——
        这正是 2026-10-18 查出的那批数据能烂过半年的原因：解析缺陷写进去的值，
        没有任何路径会把它改回来（重复同步多少次都一样）。

        去重键必须包含两个 rule id：同一 (fund, fee_type) 下申购与赎回各挂自己的规则，
        只按 (fund_code, fee_type) 查会把两个不同档位互相覆盖。
        """
        new_rate = Decimal(str(rate_percent)) / Decimal('100')
        # 必须显式 flush 再查：本仓测试会话是 autoflush=False（backend/tests/conftest.py），
        # 同一轮里刚 add 的行对后续查询不可见——不 flush 就会把「已存在」判成「不存在」，
        # 同一档位于是被插入第二次（upsert 退化成 insert）。
        db.flush()
        row = (
            db.query(FeeRatio)
            .filter(
                FeeRatio.fund_code == fund_code,
                FeeRatio.fee_type == fee_type,
                FeeRatio.purchase_rule_id == purchase_rule_id,
                FeeRatio.redeem_rule_id == redeem_rule_id,
            )
            .first()
        )
        if row is None:
            db.add(
                FeeRatio(
                    fund_code=fund_code,
                    fee_type=fee_type,
                    rate=new_rate,
                    currency=currency,
                    purchase_rule_id=purchase_rule_id,
                    redeem_rule_id=redeem_rule_id,
                )
            )
            return 'inserted'
        if float(row.rate or 0) != float(new_rate) or row.currency != currency:
            row.rate = new_rate
            row.currency = currency
            return 'updated'
        return 'unchanged'

    @staticmethod
    def apply_purchase_fee(db: Session, fund_code: str, rate_percent, currency: str = 'CNY') -> str:
        """申购费率是单值（无阶梯），落一条 (0, 无上限) 的规则即可。"""
        if rate_percent is None:
            return 'skipped'
        rule = FundService._get_or_create_purchase_rule(db, 0, None)
        return FundService._upsert_fee_ratio(
            db, fund_code, 'purchase', rate_percent, currency, purchase_rule_id=rule.id
        )

    @staticmethod
    def apply_redeem_schedule(
        db: Session, fund_code: str, schedule: List[Dict[str, Any]], currency: str = 'CNY'
    ) -> Dict[str, Any]:
        """把一份赎回阶梯**镜像**进 fee_ratios。

        ## 两条硬规则

        1. **结构非法 → 拒写**（返回 ``skipped`` 里带问题清单，库内既有数据保持不动）。
           费率缺失最多让用户手填；而一份内部矛盾、会把赎回费算成 0 的阶梯一旦落库
           就成了「权威数据」——界面看不出异常，错的只有金额。
        2. **上游已不存在的档位要删**。阶梯是上游的镜像，只增不减会让修正后的阶梯与
           旧档并存（正是同区间多行的另一条来路）。
        """
        result: Dict[str, Any] = {'inserted': 0, 'updated': 0, 'unchanged': 0, 'removed': 0, 'skipped': None}
        if not schedule:
            return result

        problems = validate_redemption_schedule(schedule)
        if problems:
            result['skipped'] = problems
            return result

        kept_rule_ids = []
        for item in schedule:
            raw_end = item.get('end_day')
            rule = FundService._get_or_create_redeem_rule(
                db, int(item['start_day']), None if raw_end is None else int(raw_end)
            )
            kept_rule_ids.append(rule.id)
            outcome = FundService._upsert_fee_ratio(
                db, fund_code, 'redeem', item['rate'], currency, redeem_rule_id=rule.id
            )
            result[outcome] += 1

        stale = (
            db.query(FeeRatio)
            .filter(FeeRatio.fund_code == fund_code, FeeRatio.fee_type == 'redeem')
            .filter(~FeeRatio.redeem_rule_id.in_(kept_rule_ids))
            .all()
        )
        for row in stale:
            db.delete(row)
        result['removed'] = len(stale)
        return result

    @staticmethod
    def sync_fund_fees(db: Session, fund_code: str) -> bool:
        """
        同步单只基金的费率信息（申购+赎回）。
        调用 xalpha 适配器拉取费率并写入 fee_ratios 表。
        返回 True 表示成功，False 表示失败。
        """
        try:
            xalpha = XalphaAdapter()
            fee_info = xalpha.fetch_fund_fee(fund_code)
            if not fee_info:
                return False

            # 费率币种：按基金份额名称特征推导（无结构化币种字段可依赖）
            fund = db.query(Fund).filter(Fund.fund_code == fund_code).first()
            currency = FundService.infer_fund_currency(
                full_name=fund.full_name if fund else '',
                name=fund.name if fund else '',
            )

            # 申购费率是单值（无阶梯）
            FundService.apply_purchase_fee(db, fund_code, fee_info.get('purchase_rate'), currency)

            # 赎回费率阶梯：结构非法 → 拒写并告警，库里既有数据保持不动
            redemption_schedule = fee_info.get('redemption_schedule', [])
            if isinstance(redemption_schedule, list):
                outcome = FundService.apply_redeem_schedule(
                    db,
                    fund_code,
                    [item for item in redemption_schedule if isinstance(item, dict)],
                    currency,
                )
                if outcome.get('skipped'):
                    logger.warning(
                        f'基金 {fund_code} 赎回费率阶梯结构非法，已拒写（既有数据不动）: '
                        + '; '.join(outcome['skipped'])
                    )
            db.commit()
            return True
        except Exception:
            db.rollback()
            logger.exception(f'同步基金 {fund_code} 费率失败')
            return False

    #: 持仓来源 → 「这份数据怎么来的」。`source` 保留原值（`tiantian` / `qieman` /
    #: `qieman_manual`），`kind` 是给前端做展示区分用的粗粒度标签：
    #: 官方接口直接给的 vs. 我们按快照抓下来的 vs. 人工导入的。
    #: ⚠️ 设计稿 §6.1 写的是 `source: 'official' | 'derived'`，实做改为「原值 + kind」两个字段——
    #: 持仓快照没有「derived」这种东西（调仓记录才是从两个快照推导的），硬套会让
    #: 「且慢快照」与「且慢自动同步」都被压成同一个 derived，反而丢掉信息。
    ADVISOR_SOURCE_KIND = {
        'tiantian': 'official',
        'qieman': 'captured',
        'qieman_manual': 'manual',
    }

    @staticmethod
    def _advisor_source_kind(sources: List[str]) -> tuple:
        """一组持仓行的 source 集合 → ``(source, kind)``。同一快照本应同源，多源时标 mixed。"""
        uniq = sorted({s for s in sources if s})
        if not uniq:
            return None, None
        if len(uniq) > 1:
            return 'mixed', 'mixed'
        src = uniq[0]
        return src, FundService.ADVISOR_SOURCE_KIND.get(src, 'other')

    @staticmethod
    def _advisor_holding_items(db, rows: List[AdvisorHolding]) -> List[dict]:
        """持仓行 → 接口项（带 ``in_local_db`` 两步法标注）。"""
        codes = [r.fund_code for r in rows]
        # 两步法关联（模型注释：组合成分不建硬外键，避免暂缺基金阻塞写入）
        known = {c for (c,) in db.query(Fund.fund_code).filter(Fund.fund_code.in_(codes)).all() if c}
        return [
            {
                'fund_code': r.fund_code,
                'fund_name': r.fund_name,
                'pre_ratio': _safe_float(r.pre_ratio),
                'after_ratio': _safe_float(r.after_ratio),
                'op_name': r.op_name,
                'in_local_db': r.fund_code in known,
            }
            for r in rows
        ]

    @staticmethod
    def build_advisor_holdings(db, code: str, as_of: Optional[date] = None) -> dict:
        """投顾组合持仓（只读）组装（#1642 B 块，从 views 下沉；投顾详情页 P0 加 ``as_of``）。

        默认返回**最新快照日**的成分基金与占比，每只带 ``in_local_db``（是否已收录进
        本地 funds 表）。``as_of`` 指定时取该快照日（历史持仓区块用）。

        组合不存在 → 抛 ``ValueError``，由视图转 404/1002；无快照日 → ``as_of_date=None``
        + 空持仓。``as_of`` 指向一个**没有快照的日期**时同样返回空持仓，但 ``as_of_date``
        回显**请求的日期**——否则调用方分不清「那天没数据」与「这个组合没数据」。
        """
        portfolio = db.query(AdvisorPortfolio).filter_by(code=code).first()
        if portfolio is None:
            raise ValueError('投顾组合不存在')

        if as_of is not None:
            wanted = as_of
        else:
            wanted = db.query(func.max(AdvisorHolding.as_of_date)).filter_by(portfolio_id=portfolio.id).scalar()
        if wanted is None:
            return {
                'code': portfolio.code,
                'name': portfolio.name,
                'platform': portfolio.platform,
                'as_of_date': None,
                'holdings': [],
            }

        rows = (
            db.query(AdvisorHolding)
            .filter_by(portfolio_id=portfolio.id, as_of_date=wanted)
            .order_by(AdvisorHolding.after_ratio.desc())
            .all()
        )
        return {
            'code': portfolio.code,
            'name': portfolio.name,
            'platform': portfolio.platform,
            'as_of_date': wanted.isoformat(),
            'holdings': FundService._advisor_holding_items(db, rows),
        }

    @staticmethod
    def build_advisor_industries(db, code: str) -> dict:
        """投顾组合行业配置（只读）组装（投顾详情页 P0）。

        天天 ``getHoldWarehouseIndustryRatio`` 落的快照，按占比倒序。**当前只有天天有**，
        且全库只有 3 行（本机实测）⇒ 绝大多数组合会得到 ``as_of_date=None`` + 空列表，
        前端据此整块隐藏，不要渲染空表。

        组合不存在 → ``ValueError`` → 视图 404/1002。
        """
        portfolio = db.query(AdvisorPortfolio).filter_by(code=code).first()
        if portfolio is None:
            raise ValueError('投顾组合不存在')

        as_of = db.query(func.max(AdvisorIndustryAlloc.as_of_date)).filter_by(portfolio_id=portfolio.id).scalar()
        if as_of is None:
            return {
                'code': portfolio.code,
                'name': portfolio.name,
                'platform': portfolio.platform,
                'as_of_date': None,
                'source': None,
                'industries': [],
            }
        rows = (
            db.query(AdvisorIndustryAlloc)
            .filter_by(portfolio_id=portfolio.id, as_of_date=as_of)
            .order_by(AdvisorIndustryAlloc.ratio.desc())
            .all()
        )
        source, _kind = FundService._advisor_source_kind([r.source for r in rows])
        return {
            'code': portfolio.code,
            'name': portfolio.name,
            'platform': portfolio.platform,
            'as_of_date': as_of.isoformat(),
            'source': source,
            'industries': [{'industry_name': r.industry_name, 'ratio': _safe_float(r.ratio)} for r in rows],
        }

    @staticmethod
    def build_advisor_holdings_history(db, code: str, as_of: Optional[date] = None) -> dict:
        """投顾组合历史持仓时点 + 指定时点明细（只读，投顾详情页 P0）。

        ## 粒度与来源（别读成「逐日持仓」）

        ``as_of_date`` 是**调仓时点**，不是逐日。且慢的持仓快照是我们按日抓的，只有
        「与上一份快照差异超过 :data:`ADVISOR_ADJUST_MIN_DELTA_PCT`」时才产生一个有意义的
        时点；天天直接给历次调仓。故 ``dates`` 的横轴是**离散时点列表**，前端必须显式写明
        「数据点 = N 个调仓时点」，不得画成连续日线（设计稿 §1 的口径）。

        ## 返回

        ``dates``：全部时点（倒序，ISO 字符串）；``as_of_date`` / ``holdings``：
        请求时点（缺省 = 最新）的明细。时点存在但组合不存在 → ``ValueError`` → 404。

        ``source`` 保留库内原值（``tiantian`` / ``qieman`` / ``qieman_manual``），
        ``kind`` 是粗粒度标签（``official`` / ``captured`` / ``manual``）——见
        :data:`ADVISOR_SOURCE_KIND` 的注释，口径与设计稿 §6.1 的偏差在那里说明。
        """
        portfolio = db.query(AdvisorPortfolio).filter_by(code=code).first()
        if portfolio is None:
            raise ValueError('投顾组合不存在')

        dates = [
            d
            for (d,) in (
                db.query(AdvisorHolding.as_of_date)
                .filter_by(portfolio_id=portfolio.id)
                .distinct()
                .order_by(AdvisorHolding.as_of_date.desc())
                .all()
            )
            if d is not None
        ]
        if not dates:
            return {
                'code': portfolio.code,
                'name': portfolio.name,
                'platform': portfolio.platform,
                'dates': [],
                'as_of_date': None,
                'source': None,
                'kind': None,
                'holdings': [],
            }

        wanted = as_of if as_of is not None else dates[0]
        rows = (
            db.query(AdvisorHolding)
            .filter_by(portfolio_id=portfolio.id, as_of_date=wanted)
            .order_by(AdvisorHolding.after_ratio.desc())
            .all()
        )
        source, kind = FundService._advisor_source_kind([r.source for r in rows])
        return {
            'code': portfolio.code,
            'name': portfolio.name,
            'platform': portfolio.platform,
            'dates': [d.isoformat() for d in dates],
            'as_of_date': wanted.isoformat(),
            'source': source,
            'kind': kind,
            'holdings': FundService._advisor_holding_items(db, rows),
        }

    @staticmethod
    def build_advisor_adjusts(db, code: str, limit: int, only_date: Optional[str]) -> dict:
        """投顾组合调仓明细（只读）组装（#1642 B 块，从 views 下沉）。

        与下沉前逐字段一致：按调仓日倒序分组；reason 同日冗余存储取首条；source 标记来源
        （``qieman_official`` 官方 / ``qieman`` 快照推导 / ``tiantian`` 官方 / ``qieman_manual`` 手动）。
        参数：``limit`` 最近 N 个调仓日（已在视图层 clamp[1,50]）；
        ``only_date`` 指定调仓日（None 表示取最新）。组合不存在 → 抛 ``ValueError``，由视图转
        404/1002；无调仓日 → 返回 adjusts=[]。
        """
        portfolio = db.query(AdvisorPortfolio).filter_by(code=code).first()
        if portfolio is None:
            raise ValueError('投顾组合不存在')

        q = db.query(AdvisorAdjustHistory.adjust_date).filter_by(portfolio_id=portfolio.id)
        if only_date:
            # 在 SQL 层过滤指定日期（#1491 评审）：原实现取全量 distinct 再内存比对；
            # 非法日期解析失败 → 空结果（与原来 isoformat 永不相等的行为一致）
            try:
                wanted_date = date.fromisoformat(only_date)
            except ValueError:
                wanted_date = None
            dates = (
                [d for (d,) in q.filter(AdvisorAdjustHistory.adjust_date == wanted_date).distinct().all()]
                if wanted_date is not None
                else []
            )
        else:
            dates = [d for (d,) in q.distinct().order_by(AdvisorAdjustHistory.adjust_date.desc()).limit(limit).all()]
        if not dates:
            return {
                'code': portfolio.code,
                'name': portfolio.name,
                'platform': portfolio.platform,
                'adjusts': [],
            }

        rows = (
            db.query(AdvisorAdjustHistory)
            .filter(
                AdvisorAdjustHistory.portfolio_id == portfolio.id,
                AdvisorAdjustHistory.adjust_date.in_(dates),
            )
            .order_by(
                AdvisorAdjustHistory.adjust_date.desc(),
                AdvisorAdjustHistory.after_ratio.desc(),
            )
            .all()
        )

        # 按调仓日分组；reason 同日冗余存储，取首条即可
        grouped: Dict[str, dict] = {}
        for r in rows:
            d = r.adjust_date.isoformat()
            bucket = grouped.setdefault(d, {'adjust_date': d, 'reason': r.reason, 'source': r.source, 'items': []})
            if not bucket['reason'] and r.reason:
                bucket['reason'] = r.reason
            bucket['items'].append(
                {
                    'fund_code': r.fund_code,
                    'fund_name': r.fund_name,
                    'op_name': r.op_name,
                    'pre_ratio': _safe_float(r.pre_ratio),
                    'after_ratio': _safe_float(r.after_ratio),
                }
            )
        adjusts = [grouped[d.isoformat()] for d in sorted(dates, reverse=True) if d.isoformat() in grouped]
        return {
            'code': portfolio.code,
            'name': portfolio.name,
            'platform': portfolio.platform,
            'adjusts': adjusts,
        }


def _safe_float(v) -> Optional[float]:
    """SafeNumeric 读回是 Decimal，Flask jsonify 会把它序列化成字符串，必须显式转 float。"""
    return float(v) if v is not None else None
