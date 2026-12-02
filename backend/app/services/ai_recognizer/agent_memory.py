# -*- coding: utf-8 -*-
"""跨会话长期记忆（D149）：白名单、规则抽取、注入渲染、读写。

**只收「偏好与约束」，不收「数据与结论」。** 这条边界是整个模块的前提：

- 数据（持仓 / 净值 / 收益）的真相在库里，必须现查工具；写进记忆就是第二份会过期的
  事实，且无法校验——与「所有数值只在 ToolExecutor 执行后注入」的铁律直接冲突。
- 模型过去的分析结论同理：回灌会把幻觉固化成前提，且每轮越来越自信。

因此本模块存的只有三类东西：**回答偏好**（简洁/详细）、**关注维度**（回撤/成本/…）、
**禁令与自述**（不要推荐基金 / 我做外贸）。它们不参与工具参数，只进 prompt 的聚焦段。

写入权归服务端（D124 的同一结论，且强度更高——本表每轮回灌）：
P0 只从用户原话里按规则抽取，模型没有写入口。P1 若要放开模型提议，只能填枚举值
且需用户确认；自由文本永远只走「记住：」显式入口。

与 ``key_facts`` 的分工：那张卡是**会话内**焦点（这次在看什么标的），随会话结束消失；
本模块是**跨会话**偏好（这个人一贯怎么要答案）。两者都进 prompt，但优先级不同：
当前提问 > 焦点卡 > 长期记忆 > 摘要。

## 合规判定的一个反直觉点

**不能拿 ``safety.filter_output`` 直接判所有记忆的写入。** 它的 R3 规则命中「推荐」等词，
用于拦截**模型输出**的越界主张；而用户说「以后不要给我推荐基金」是**禁令**，字面相同、
语义相反。若一律过 ``filter_output``，这条最该被记住的约束反而写不进去。

故分两路：
- ``avoid_topics``：不过 ``filter_output``，只做长度 + 短语表约束（值本身是防护性的）；
- ``self_profile``：过 ``filter_output``（它是唯一能携带「XX 明年必涨」这类断言的入口）。

已知边界：``avoid_topics`` 理论上可被写入祈使内容。P0 接受该风险——注入者只能影响
自己的对话，且单条 40 字上限；P1 上枚举化后再收紧。
"""

import json
import re
from typing import Optional

from loguru import logger
from sqlalchemy.orm import Session as OrmSession
from sqlalchemy.orm import object_session

from app.core.exceptions import ErrorCode, SBException
from app.core.time_utils import now_shanghai
from app.domains.agent.models import AgentMemory
from app.services.ai_recognizer.safety import filter_output

__all__ = [
    'MEMORY_CAP',
    'MEMORY_KEYS',
    'MEMORY_LABELS',
    'apply_explicit',
    'clear',
    'delete_owned',
    'extract_explicit',
    'list_for_user',
    'load_active',
    'normalize',
    'prepare',
    'prompt_lines',
    'render',
    'touch',
]

# 键 → 允许值；None 表示自由形态（另有校验）。新增键必须先在这里开口子，
# 否则 normalize 一律丢弃——白名单是唯一入口，不是建议。
MEMORY_KEYS = {
    'answer_style': ('concise', 'detailed'),
    'focus_dimension': ('drawdown', 'cost', 'return', 'risk', 'behavior'),
    'avoid_topics': None,  # 列表键，JSON 数组文本存
    'self_profile': None,  # 自由文本，仅「记住：」入口
}
LIST_KEYS = frozenset({'avoid_topics'})

# 渲染顺序固定（prompt 可预期，测试可断言）；键序即注入顺序
MEMORY_LABELS = {
    'answer_style': '回答风格',
    'focus_dimension': '关注维度',
    'avoid_topics': '避免话题',
    'self_profile': '自我描述',
}

# 枚举值 → 中文展示（**只用于 prompt 渲染**）。存的是枚举（可校验、可迁移），
# 给模型看的是中文（少歧义）；两者分层，改文案不必动数据。
MEMORY_VALUE_LABELS = {
    'answer_style': {'concise': '简洁', 'detailed': '详细'},
    'focus_dimension': {
        'drawdown': '回撤',
        'cost': '成本',
        'return': '收益',
        'risk': '风险',
        'behavior': '交易行为',
    },
}

# 注入 prompt 的总字符上限。约为 SUMMARY_CAP(3000) 的 1/6——它是每轮固定成本，
# 500 中文字 ≈ 350 token，日均 200 轮约占当日预算（30 万）的 23%，再大会挤占工具输出。
MEMORY_CAP = 500
MEMORY_MAX_ITEMS = 20  # 单用户条目上限（超出拒绝新增，不静默淘汰）
SELF_PROFILE_CAP = 120
AVOID_TOPIC_CAP = 40
AVOID_TOPICS_MAX = 5

# ── 规则抽取的词表 ───────────────────────────────────────────────────────────
# 宁缺勿错：错的偏好比没有偏好更坏——它每轮都在，且用户不知道它从哪来。

_STYLE_RULES = (
    ('concise', ('简洁', '简短', '短点', '短一点', '别啰嗦', '不要啰嗦', '精简', '说重点', '直接说结论')),
    ('detailed', ('详细', '展开', '多讲', '具体点', '说细一点')),
)
# 祈使线索：没有它就不是「要我怎么答」，而是「在评价某段文字」。
# 例：「这个报告很简洁」不该落库，「以后简洁点」才该。
_IMPERATIVE_CUES = ('以后', '回答', '说', '讲', '请', '麻烦', '尽量', '点')

_FOCUS_CUES = ('关心', '关注', '主要看', '更在意', '看重', '重点是', '最在意')
_FOCUS_RULES = (
    ('drawdown', ('回撤', '跌得多', '亏多少')),
    ('cost', ('成本', '手续费', '费用', '费率')),
    ('return', ('收益', '赚多少', '回报')),
    ('risk', ('风险', '波动')),
    ('behavior', ('交易行为', '买卖习惯', '换手', '操作习惯')),
)

_NEGATIONS = ('不要', '别', '禁止', '不想', '不用', '别再')
_AVOID_RULES = (
    ('推荐基金', ('推荐基金', '推基金', '荐基')),
    ('推荐股票', ('推荐股票', '荐股', '推股票')),
    ('预测涨跌', ('预测涨跌', '预测走势', '猜涨跌', '预测价格')),
    ('点评基金经理', ('点评基金经理', '评价基金经理', '评判基金经理')),
)

# 「记住」是字面指令；「记得」不算（「我不记得了」是提问，不是要我们记东西）
_PROFILE_RE = re.compile(r'记住\s*[:：]?\s*(.+)')


def _split_sentences(text: str) -> list:
    """按句末标点切分；不按逗号切——「记住：我做外贸，收入不稳定」是一个整体。"""
    return [s.strip() for s in re.split(r'[。！？；\n]', text or '') if s.strip()]


def _parse_list(raw) -> list:
    """列表键的读路径：接受 JSON 文本 / 原始 list / 单条文本，坏数据一律当空。

    单条文本（如 ``'推荐基金'``）不是合法 JSON 数组，按一条处理——调用方不必
    区分「从库里读出来的 JSON」与「刚从用户原话抽出来的单条」。
    """
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return []
        try:
            parsed = json.loads(text)
        except (json.JSONDecodeError, TypeError):
            parsed = None
        items = parsed if isinstance(parsed, list) else [text]
    elif isinstance(raw, list):
        items = raw
    else:
        return []
    out = []
    for item in items:
        if isinstance(item, str) and item.strip():
            value = item.strip()[:AVOID_TOPIC_CAP]
            # 去重放在读路径：写路径的 _upsert 也去重，但库里可能已有历史脏值
            # （同一话题写两次），读时收敛比「只在写时防」更彻底。
            if value not in out:
                out.append(value)
    return out[:AVOID_TOPICS_MAX]


def normalize(key, value) -> Optional[str]:
    """白名单 + 枚举 + 长度校验：唯一允许落库的形态；不合法返回 None（不抛异常）。

    列表键返回 JSON 数组文本（与单值键共用 ``Text`` 列），单值键返回纯文本。
    键序固定由 ``MEMORY_LABELS`` 决定，这里不排序——排序是渲染的事。
    """
    if key not in MEMORY_KEYS:
        return None
    allowed = MEMORY_KEYS[key]

    if key in LIST_KEYS:
        items = _parse_list(value)
        return json.dumps(items, ensure_ascii=False) if items else None

    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if allowed is not None:
        return text if text in allowed else None
    cap = SELF_PROFILE_CAP if key == 'self_profile' else 80
    return text[:cap]


def _match_style(sentence: str) -> Optional[str]:
    """回答风格：命中词 + 祈使线索，缺一不可（「这个报告很简洁」是评价，不是指令）。"""
    for style, words in _STYLE_RULES:
        if any(w in sentence for w in words) and any(c in sentence for c in _IMPERATIVE_CUES):
            return style
    return None


def _match_focus(sentence: str) -> Optional[str]:
    """关注维度：必须先有 cue（关心/关注/…），避免「回撤好大」这类感慨被当成偏好。"""
    if not any(cue in sentence for cue in _FOCUS_CUES):
        return None
    for dimension, words in _FOCUS_RULES:
        if any(w in sentence for w in words):
            return dimension
    return None


def _match_avoid(sentence: str) -> Optional[str]:
    """禁令：否定词 + 短语表，两者都要（「推荐基金」单独出现是陈述，不是禁令）。"""
    if not any(neg in sentence for neg in _NEGATIONS):
        return None
    for topic, phrases in _AVOID_RULES:
        if any(p in sentence for p in phrases):
            return topic
    return None


def _match_profile(sentence: str) -> Optional[str]:
    match = _PROFILE_RE.search(sentence)
    profile = match.group(1).strip() if match else ''
    return profile or None


def extract_explicit(text) -> list:
    """从用户原话抽显式指令，返回 ``[(key, value), ...]``；宁缺勿错。

    三类偏好规则各自独立判定，命中即产出；本句若已被它们认领，则不再当
    ``self_profile``——「记住：以后不要推荐基金」是禁令，不是自我介绍。
    """
    if not isinstance(text, str) or not text.strip():
        return []

    found = []
    for sentence in _split_sentences(text):
        handled = False
        for key, matched in (
            ('answer_style', _match_style(sentence)),
            ('focus_dimension', _match_focus(sentence)),
            ('avoid_topics', _match_avoid(sentence)),
        ):
            if matched:
                found.append((key, matched))
                handled = True

        if not handled:
            profile = _match_profile(sentence)
            if profile:
                found.append(('self_profile', profile))

    return found


def render(rows) -> str:
    """把记忆行拼成 prompt 段；超 ``MEMORY_CAP`` 按**整条**丢弃，不留半条。

    半条「避免话题=推荐基」比没有更坏——模型会把残句当完整约束。故先按固定键序
    逐条累加，放不下就跳过该条（后面的短条目仍可能放得下，但这里选择「遇到第一条
    放不下即停」，保证顺序稳定、可预期）。
    """
    if not rows:
        return ''
    by_key = {row.key: row for row in rows}
    parts = []
    total = 0
    for key in MEMORY_LABELS:
        row = by_key.get(key)
        if row is None:
            continue
        if key in LIST_KEYS:
            value = '、'.join(_parse_list(row.value))
        else:
            raw = (row.value or '').strip()
            value = MEMORY_VALUE_LABELS.get(key, {}).get(raw, raw)
        if not value:
            continue
        piece = f'{MEMORY_LABELS[key]}={value}'
        if total + len(piece) + 1 > MEMORY_CAP:
            logger.warning('[agent.memory] 长期记忆超出 {} 字，丢弃键 {} 及其后条目', MEMORY_CAP, key)
            break
        parts.append(piece)
        total += len(piece) + 1
    return '；'.join(parts)


def load_active(db: OrmSession, user_id: int) -> list:
    """取本人记忆并按注入优先级排序：explicit 先，同源最近使用在前。

    **不要用 ``order_by(source)``**——'explicit' > 'rule' 只是字典序巧合，
    改一个枚举值就会静默反转。排序在 Python 侧显式写出来。
    """
    rows = db.query(AgentMemory).filter(AgentMemory.user_id == user_id).all()
    rows.sort(key=lambda r: (r.source != 'explicit', -(r.last_used_at.timestamp() if r.last_used_at else 0)))
    return rows[:MEMORY_MAX_ITEMS]


def _get_row(db: OrmSession, user_id: int, key: str) -> Optional[AgentMemory]:
    return (
        db.query(AgentMemory)
        .filter(AgentMemory.user_id == user_id, AgentMemory.key == key)
        .first()
    )


def _upsert(db: OrmSession, user_id: int, key: str, value: str) -> None:
    """写入单条：单值键覆盖，列表键追加去重。整体重赋 ``value``（保持单一写路径）。"""
    row = _get_row(db, user_id, key)
    if key in LIST_KEYS:
        merged = _parse_list(row.value) if row is not None else []
        for item in _parse_list(value):
            if item not in merged:
                merged.append(item)
        # 超上限丢最旧（追加序即时间序），不静默丢最新
        merged = merged[-AVOID_TOPICS_MAX:]
        value = json.dumps(merged, ensure_ascii=False)

    if row is None:
        count = db.query(AgentMemory).filter(AgentMemory.user_id == user_id).count()
        if count >= MEMORY_MAX_ITEMS:
            # 静默丢用户数据比报错更坏：拒绝新增并留痕，让运维看得见
            logger.warning('[agent.memory] 用户 {} 记忆已达 {} 条上限，忽略新增键 {}', user_id, MEMORY_MAX_ITEMS, key)
            return
        db.add(AgentMemory(user_id=user_id, key=key, value=value, source='explicit'))
    else:
        row.value = value
        row.source = 'explicit'


def apply_explicit(db: OrmSession, user_id: int, text: str) -> list:
    """从本轮原话抽取并落库；返回写入的键名（日志 / 测试用）。

    **写后必须 flush**：本仓 ``autoflush=False``（core/database.py:299），不 flush
    的话紧随其后的 ``load_active`` 看不到本轮新写入的行——「同一轮生效」会静默失效，
    且只在真机路径暴露。只 flush 不 commit（conventions §2.13：提交归请求边界）。
    """
    written = []
    for key, value in extract_explicit(text):
        normalized = normalize(key, value)
        if normalized is None:
            continue
        if key == 'self_profile':
            verdict = filter_output(normalized, used_tools=True)
            if verdict.blocked:
                logger.warning('[agent.memory] 自述含越界内容，拒绝写入：{}', verdict.hit_rules)
                continue
        _upsert(db, user_id, key, normalized)
        written.append(key)

    if written:
        db.flush()
        logger.info('[agent.memory] 写入长期记忆键 {}', written)
    return written


def prompt_lines(rows) -> list:
    """注入用的整行（含固定前缀）；无记忆返回 ``[]``，调用方 ``lines +=`` 即可。

    冲突裁决写进文案而不是只写注释：用户这轮说「详细讲」时，模型要敢于无视
    「回答风格=简洁」，否则记忆会把对话钉死在过去。
    """
    block = render(rows)
    if not block:
        return []
    return [f'用户长期偏好（跨会话；与本轮提问冲突时，一律以本轮为准）：{block}']


def prepare(session, text: str) -> list:
    """本轮入口：**先写后读**，返回要注入的记忆行；任何异常降级为空（旁路）。

    接收 session 而不是 db，是为了把 ``object_session`` 也包进保护范围——
    ``_write_trace`` 的教训：旁路层不能成为新的故障点（trace 测试会把
    ``object_session`` 打成抛异常，验证主流程不受影响）。离线直调（未挂
    Session）返回空，与 trace 同口径。

    顺序收在模块内部：先写后读，本轮刚说的偏好本轮生效。反了不会报错，
    只会静默失效，且只在真机路径暴露——所以不把这条纪律留给调用方。
    """
    try:
        db = object_session(session)
        if db is None:
            return []
        apply_explicit(db, session.user_id, text)
        return load_active(db, session.user_id)
    except Exception:  # noqa: BLE001  记忆层失败绝不打断对话
        logger.warning('[agent.memory] 长期记忆读写失败（旁路继续）')
        return []


def touch(rows) -> None:
    """命中计数与最近使用时间；旁路操作，失败只告警（同 _write_trace 的取舍）。"""
    if not rows:
        return
    try:
        now = now_shanghai()
        for row in rows:
            row.hit_count = (row.hit_count or 0) + 1
            row.last_used_at = now
    except Exception:  # noqa: BLE001  记忆计数失败绝不打断对话
        logger.warning('[agent.memory] 命中计数失败（旁路继续）')


def list_for_user(db: OrmSession, user_id: int) -> list:
    """管理面板读路径：``value`` 已反序列化，前端不必知道列表键的存储形态。"""
    rows = load_active(db, user_id)
    return [
        {
            'id': row.id,
            'key': row.key,
            'label': MEMORY_LABELS.get(row.key, row.key),
            'value': _parse_list(row.value) if row.key in LIST_KEYS else (row.value or ''),
            'source': row.source,
            'hit_count': row.hit_count or 0,
            'last_used_at': row.last_used_at.isoformat() if row.last_used_at else None,
            'created_at': row.created_at.isoformat() if row.created_at else None,
        }
        for row in rows
    ]


def delete_owned(db: OrmSession, *, memory_id: int, user_id: int) -> None:
    """删除单条；不存在 / 不属于本人一律 404（不泄露存在性，与 session_store 同口径）。"""
    row = (
        db.query(AgentMemory)
        .filter(AgentMemory.id == memory_id, AgentMemory.user_id == user_id)
        .first()
    )
    if row is None:
        raise SBException(ErrorCode.RESOURCE_NOT_FOUND.code, '记忆不存在', 404)
    db.delete(row)
    db.flush()


def clear(db: OrmSession, *, user_id: int) -> int:
    """清空本人全部记忆，返回删除条数（前端「全部清除」）。

    逐个 ``db.delete`` 而不是 bulk delete：``touch`` 会改行但不 flush，bulk delete
    配合 ``synchronize_session=False`` 会让 session 里仍持有那些「已删但 ORM 不知道」
    的对象，下一次 flush 尝试 UPDATE 时抛 ``StaleDataError``。条数上限 20，逐个删
    的成本可以忽略，换来的是 identity map 始终一致。
    """
    rows = db.query(AgentMemory).filter(AgentMemory.user_id == user_id).all()
    for row in rows:
        db.delete(row)
    db.flush()
    return len(rows)
