# -*- coding: utf-8 -*-
"""工具参数的「槽位」分类：这个参数**是什么东西**，以及能不能替用户解析。

为什么需要这一层
----------------
2026-12-20 实测：能力卡与执行层都假设「调用方手里已经是规范代码」。
用户只记得名称（「易方达蓝筹精选」），记不住 6 位编码；模型拿到名称也没有解析入口，
只能回头问用户要编码。于是能力卡成了摆设、对话在缺参处打转。

逐个工具写匹配表不可维护：自有 34 个工具 + MCP 采样 114 个 schema，共 65 个不同的
必填参数名，且上游随时改。本模块按**参数名**分类（`fund_code` / `fundCode` /
`fundCodeList` 等是同一个族的变体），尺寸与工具数量解耦；新增工具只要参数名落在
既有族里就自动获得解析，落在族外由 `scripts/guard_tool_param_slots.py` 在 CI 里报出来。

三条纪律
--------
1. **能替才替，替不了就别动**：只有 `is_canonical` 判明「不是规范形态」才去解析；
   解析不到（本地没有该标的）**原样放行**，不阻断——上游可能本来就收名称
   （如 `ttfund_nav_history.fund_id` 的 description 明确写「基金代码或基金名称」）。
2. **多候选一律不猜**：A/C 份额费率与净值不同，`易方达蓝筹` 命中两只时抛
   ``NeedsChoice``，把候选交回调用方（模型/用户）选，绝不取第一个。
3. **经理类的 id 一律不代填**：各平台的基金经理 ID 互不相通（华泰 `personalCodes`
   是恒生聚源内码、天天基金是自己的 manager_id，实测串用会 HTTP 400），
   所以 ``manager`` 只用于**展示与两跳检索**，`normalize` 对经理参数原样透传。
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from loguru import logger

from app.services.common.api import is_manager_symbol

#: 槽位种类。`opaque` = 上游内部编号（本地无从推断），`text` 见 FREE_TEXT_PARAMS。
KIND_FUND = 'fund'
KIND_MANAGER = 'manager'
KIND_INDEX = 'index'
KIND_STOCK = 'stock'
KIND_ADVISOR = 'advisor'
KIND_OPAQUE = 'opaque'
#: 自由文本（question / query / keyword…）：能力卡用普通输入框，输入原文即问句。
KIND_TEXT = 'text'

#: 能在本地名录里解析出代码的种类（`manager` 不在内：见模块头纪律 3；
#: `advisor` 走 market 域 `advisor_portfolios`，见 target_resolver_advisor）。
RESOLVABLE_KINDS = frozenset({KIND_FUND, KIND_INDEX, KIND_STOCK, KIND_ADVISOR})

#: 能力卡要就地在输入框里收集的种类（含 manager：用户说得清人名）。
INLINE_KINDS = frozenset({KIND_FUND, KIND_MANAGER, KIND_INDEX, KIND_STOCK, KIND_ADVISOR})

#: 参数名 → 槽位。**唯一一张表**：新增工具不需要改这里，除非引入了新族的参数名。
PARAM_SLOTS: Dict[str, str] = {
    # 基金（自有工具 / 天天基金 / 且慢 / 万得口径都在此族）
    'fund_code': KIND_FUND,
    'fund_codes': KIND_FUND,
    'fund_id': KIND_FUND,
    'fcode': KIND_FUND,
    'fundCode': KIND_FUND,
    'fundCodes': KIND_FUND,
    'fundCodeList': KIND_FUND,
    'fundList': KIND_FUND,
    'fundId': KIND_FUND,
    'symbol': KIND_FUND,
    # 组合（投顾组合代码，如 ZH032680）
    'code': KIND_ADVISOR,
    # 基金经理：只展示/两跳，不代填 id（各平台 id 不相通）
    'manager_id': KIND_MANAGER,
    'manager_name': KIND_MANAGER,
    'managerName': KIND_MANAGER,
    'mgr_code': KIND_MANAGER,
    # 上游内部编号：本地无从推断，只给提示
    'fundKey': KIND_OPAQUE,
    'rzrqFundKey': KIND_OPAQUE,
    'custId': KIND_OPAQUE,
    'manualId': KIND_OPAQUE,
    'poCode': KIND_OPAQUE,
    'poCodes': KIND_OPAQUE,
    'assetPlanId': KIND_OPAQUE,
    'personalCodes': KIND_OPAQUE,
    'typeCodes': KIND_OPAQUE,
    # 证券：上游多是代码（600519.SH），名称换码由 resolve_target 承担
    'stockCode': KIND_STOCK,
    'stockCodes': KIND_STOCK,
}

#: 自由文本参数：不解析，但决定能力卡用「普通输入框」而不是标的搜索框。
FREE_TEXT_PARAMS = frozenset({'question', 'query', 'keyword', 'fundNameOrCode', 'fund_name', 'fundName'})

#: 已分类但**不参与解析**的参数（日期/分页/数值/枚举/服务端注入）。
#: 登记它们的目的只有一个：让守卫能区分「已确认不需要解析」与「新参数没人管」。
NON_TARGET_PARAMS = frozenset(
    {
        # 服务端注入
        'family_id',
        'user_id',
        # 时间
        'period',
        'periods',
        'start_date',
        'end_date',
        'startDate',
        'endDate',
        'as_of',
        'range',
        'begin',
        'end',
        'begin_date',
        'end_date',
        'date',
        'reportDate',
        'report_period',
        'period_mode',
        'openDate',
        'closeDate',
        'confirmDate',
        'monthList',
        'year',
        'timeRange',
        'timePeriod',
        'timeInterval',
        'dimensionType',
        'beforeDays',
        'afterDays',
        'txnTime',
        # 分页 / 条数
        'limit',
        'offset',
        'page',
        'pageNum',
        'pageSize',
        'page_index',
        'page_size',
        'pageNo',
        'count',
        'size',
        'maxResultSize',
        'window',
        # 枚举 / 开关 / 排序 / 形态
        'order',
        'op_type',
        'favorite',
        'status',
        'pinned',
        'dimension',
        'include_cash_equivalents',
        'benchmark',
        'search_type',
        'sortField',
        'sortOrder',
        'sortColumn',
        'type',
        'op',
        'operator',
        'holding_type',
        'holdingType',
        'assetType',
        'aftype',
        'issusp',
        'afdate',
        'category',
        'tradeStatus',
        'bondType',
        'sumRatingType',
        'bondAlterType',
        'calculationMethod',
        'frequency',
        'scope',
        'groupBy',
        'isDesc',
        'indexes',
        'path',
        # 数值
        'threshold',
        'thresholdList',
        'divingThreshold',
        'periodCount',
        'simulationCount',
        'totalAssets',
        'totalLiabilities',
        'liquidAssets',
        'currentLiabilities',
        'investmentAssets',
        'investmentLiabilities',
        'annualIncome',
        'annualExpense',
        'annualInvestmentIncome',
        'monthlyEssentialExpense',
        'totalInvestableAssets',
        'currentInvestableAssets',
        'weights',
        'holdings',
        'holdingList',
        'familyMembers',
        'returnRateConfig',
        'continuousIncome',
        'continuousExpenses',
        'oneTimeIncome',
        'oneTimeExpenses',
        'shortMediumTermScheme',
        'strategyCode',
        'strategyCodes',
        'toolName',
        'arguments',
    }
)

#: 由指数专用规范化器（``tool_arg_normalizer``）接管的参数：本表不再处理，
#: 避免两条改写链互相覆盖（指数名 → 指数代码 的规则比通用槽位更细）。
OWNED_BY_INDEX_NORMALIZER = frozenset({'windcode'})

_CANONICAL = {
    KIND_FUND: re.compile(r'^\d{6}$'),
    KIND_ADVISOR: re.compile(r'^[A-Za-z]{1,3}\d{4,8}$'),
    KIND_INDEX: re.compile(r'^\d{6}(\.(SH|SZ|CSI|CNI|BJ))?$', re.IGNORECASE),
    KIND_STOCK: re.compile(r'^(\d{6}(\.(SH|SZ|BJ))?|[A-Z]{1,5})$', re.IGNORECASE),
}

#: 经理裸码 / 简码形态（不带命名空间前缀那一支）。带前缀的判定走 ``is_manager_symbol``
#: ——前缀字面量与判断只在唯一归一处（`services/common/manager_symbol.py`），这里不再抄一份。
_MANAGER_BARE_RE = re.compile(r'^([0-9a-f]{8,}|\d{4,})$', re.IGNORECASE)

#: 候选上限（回给模型的列表不能比原问题还长）
MAX_CANDIDATES = 5

#: 槽位 note 的截断长度
_CLIP = 40

#: 自动解析结果的状态
STATUS_EXACT = 'exact'  # 已是规范形态，未改动
STATUS_RESOLVED = 'resolved'  # 唯一命中，已替换
STATUS_PASSTHROUGH = 'passthrough'  # 不该/不能替换（经理 id、opaque）
STATUS_UNRESOLVED = 'unresolved'  # 本地查不到，原样放行（上游可能收名称）


class NeedsChoice(Exception):
    """一个参数命中多个候选：不猜，交回调用方选（A/C 份额即典型）。"""

    def __init__(self, param: str, query: str, candidates: List[dict], kind: str = '') -> None:
        self.param = param
        self.query = query
        self.candidates = candidates
        self.kind = kind
        super().__init__(f'参数 {param} 的取值「{query}」对应多个候选，需要指定其中一个')


def slot_kind(param: str) -> Optional[str]:
    """参数名 → 槽位种类；未登记返回 None（= 不改写，保持原行为）。"""
    return PARAM_SLOTS.get(str(param or '').strip())


def is_canonical(kind: str, value: str) -> bool:
    """值是否已是该种类的规范形态（规范形态一律不动，省一次查询）。"""
    text = str(value or '').strip()
    if not text:
        return False
    if kind == KIND_MANAGER:
        return is_manager_symbol(text) or bool(_MANAGER_BARE_RE.fullmatch(text))
    pattern = _CANONICAL.get(kind)
    if pattern is None:
        return False
    return bool(pattern.fullmatch(text))


def is_displayable(kind: str) -> bool:
    """能力卡是否该为这个种类开「搜索框」（而非普通输入框）。"""
    return kind in INLINE_KINDS


def opaque_hint(param: str) -> str:
    """上游内部编号的提示文案（本地无从推断，只能请调用方用同源搜索换）。"""
    return f'参数 {param} 是上游系统的内部编号，本地无法解析；请先用该数据源自带的搜索工具换取，不要猜。'


def missing_message(param: str) -> str:
    """缺必填参数时给模型的可执行文案（替代「缺少必填参数: x」这种死路）。"""
    kind = slot_kind(param)
    if kind in RESOLVABLE_KINDS:
        return (
            f'缺少必填参数 {param}。若用户给的是名称，先调用 resolve_target(kind="{kind}", '
            f'query=<用户原话>) 换成代码，**不要**向用户索要编码。'
        )
    if kind == KIND_MANAGER:
        return f'缺少必填参数 {param}（基金经理）。可用 resolve_target(kind="manager", query=<姓名>) 先确认是哪位。'
    return f'缺少必填参数: {param}'


def _clip(text: str) -> str:
    clean = ' '.join(str(text or '').split())
    return clean if len(clean) <= _CLIP else clean[:_CLIP] + '…'


def _entries(value: Any) -> List[Tuple[int, str]]:
    """把参数值展开成 [(下标, 文本)]；数组参数逐项解析，非字符串元素跳过。"""
    if isinstance(value, list):
        return [(i, item) for i, item in enumerate(value) if isinstance(item, str) and item.strip()]
    if isinstance(value, str) and value.strip():
        return [(-1, value)]
    return []


def _write_back(out: Dict[str, Any], param: str, value: Any, index: int, new_value: str) -> None:
    if index < 0:
        out[param] = new_value
    else:
        updated = list(value)
        updated[index] = new_value
        out[param] = updated


def _apply_pending(pending: List[Tuple[str, Any, int, str, str]], out: Dict[str, Any], touched: List[dict]) -> None:
    """把待解析项交给 ``target_resolver``：唯一才替换，多候选抛 ``NeedsChoice``，查不到放行。

    会话必须是 **market 域**：基金 / 经理 / 指数 / 证券 / 投顾组合五张名录都在 market 域，
    而 ``tool_session()`` 是应用库会话——双库模式下读 market 表会「查得到但一条都没有」，
    症状和「本地确实没有这只基金」完全一样（2026-12-20 测试实测）。
    """
    from app.core import database
    from app.services.ai_recognizer.target_resolver import resolve_slot

    with database.market_session() as db:
        for param, value, index, text, kind in pending:
            resolution = resolve_slot(kind, text, db=db)
            if resolution.status == 'unique':
                _write_back(out, param, value, index, resolution.candidates[0]['code'])
                touched.append(
                    {
                        'param': param,
                        'status': STATUS_RESOLVED,
                        'kind': kind,
                        'from': _clip(text),
                        'to': resolution.candidates[0]['code'],
                        'via': resolution.via,
                    }
                )
            elif resolution.status == 'ambiguous':
                raise NeedsChoice(param, text, resolution.candidates[:MAX_CANDIDATES], kind)
            else:
                touched.append({'param': param, 'status': STATUS_UNRESOLVED, 'kind': kind, 'value': _clip(text)})


def normalize(tool_name: str, params: Any, note: Optional[dict] = None) -> Tuple[Any, Optional[dict]]:
    """执行前的槽位规范化：返回 ``(params, note)``；多候选抛 ``NeedsChoice``。

      零查询、零行为变化（绝大多数模型调用属于这一类）；
    - ``manager`` / ``opaque`` 原样透传，只在 note 里留一句提示；
    - 本地查不到候选时**放行**（``unresolved``）——上游可能本来就接受名称，
      阻断会把「本来能跑通的调用」变成红（与「能替才替」纪律一致）。
    """
    if not isinstance(params, dict):
        return params, note
    touched: List[dict] = []
    out = dict(params)
    #: 待解析项：(参数名, 原值, 数组下标, 文本, 槽位)。先收集、再开一次只读会话。
    pending: List[Tuple[str, Any, int, str, str]] = []
    for param, value in list(params.items()):
        kind = slot_kind(param)
        if kind is None:
            continue
        for index, text in _entries(value):
            if kind == KIND_MANAGER:
                touched.append({'param': param, 'status': STATUS_PASSTHROUGH, 'kind': kind, 'value': _clip(text)})
            elif kind == KIND_OPAQUE:
                touched.append({'param': param, 'status': STATUS_PASSTHROUGH, 'kind': kind, 'hint': opaque_hint(param)})
            elif is_canonical(kind, text):
                # 规范形态不入 note：绝大多数模型调用都是代码，多一条 note 会改变
                # 所有工具的返回信封（_arg_norm 键出现即打破既有逐键相等的用例）。
                continue
            else:
                pending.append((param, value, index, text, kind))
    if pending:
        try:
            _apply_pending(pending, out, touched)
        except NeedsChoice:
            raise
        except Exception:  # noqa: BLE001  旁路：规范化失败退回原参数，不影响工具主链路
            logger.exception('[agent.slots] normalize failed tool={}', tool_name)
            return params, note
    if not touched:
        return params, note
    merged = {**(note or {}), 'tool': (note or {}).get('tool') or tool_name, 'slots': touched}
    return out, merged


__all__ = [
    'FREE_TEXT_PARAMS',
    'INLINE_KINDS',
    'KIND_ADVISOR',
    'KIND_FUND',
    'KIND_INDEX',
    'KIND_MANAGER',
    'KIND_OPAQUE',
    'KIND_STOCK',
    'KIND_TEXT',
    'NON_TARGET_PARAMS',
    'NeedsChoice',
    'OWNED_BY_INDEX_NORMALIZER',
    'PARAM_SLOTS',
    'RESOLVABLE_KINDS',
    'STATUS_EXACT',
    'STATUS_PASSTHROUGH',
    'STATUS_RESOLVED',
    'STATUS_UNRESOLVED',
    'is_canonical',
    'missing_message',
    'normalize',
    'opaque_hint',
    'slot_kind',
]
