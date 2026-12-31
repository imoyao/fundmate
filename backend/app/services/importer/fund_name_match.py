# -*- coding: utf-8 -*-
"""导入侧：按名称批量反查基金代码（N+1 治理）+ 名称猜测（辅助补码）。

WHY
---
理财通 / 支付宝等账单导出没有基金代码，只能靠产品名反查。旧实现
`ParsingMixin._match_fund_by_name` 对**每条**无代码记录单独跑一轮查询：
持仓 symbol 全表 + 自选 symbol 全表 + 全库 ilike（3 条 SQL），且逐条 `@show_time`
打印。理财通实测 21 次调用 ≈ 0.7s，行数一多就撞穿 axios 10s 超时——预览页
直接报 `timeout of 10000ms exceeded`（截图 #3611）。旧代码的 `match_cache`
只挡住同名重复行，账单里基金名各不相同，缓存几乎不命中。

本模块两条**互不干扰**的链路：

1. **精确匹配** :func:`match_funds_by_names`（解析期调用，成本冻结）
   固定 3 条 SQL，与记录数 / 名称数无关：
   a. 持仓 symbol 集合（user 域，一次全表）；
   b. 自选 symbol 集合（user 域，一次全表）；
   c. 候选基金 `(code, name)`（market 域，`or_(ilike...)` 一次取回）。
   口径与逐条版**逐字等价**，由两个回归网锁定：
   - `tests/services/importer/test_cross_domain_fund_match.py`（#1605 零 join + 行为口径）；
   - `tests/services/importer/test_fund_name_match_batch.py`（SQL 次数与批量等价）。
   **不要在这里加 LIKE 变体或 full_name 条件**：实测 LIKE 条件数与耗时近似线性
   （40 条件 354ms / 79 条件 764ms / 240 条件 2388ms，本机 SQLite），解析期
   是首屏路径，加不起（2026-12-18 实测）。

2. **名称猜测** :func:`guess_funds_by_names`（**不在解析期调用**，由前端按需触发）
   账单名与库内标准名常有系统性差异——「平安短债债券E」vs「平安短债E」、
   「交银周期回报C」vs「交银周期回报灵活配置混合C」。精确匹配要求子串命中，
   这类差异一律漏掉（实测 40 条真值只命中 16 条 = 40%）。

   猜测走**全表一次取回 + 内存索引**，而不是再加 LIKE 条件：27k 行一次取回
   实测 58~80ms，比 79 个 LIKE 条件（764ms）快一个量级，且语句数恒为 1。
   索引带进程内缓存（:data:`INDEX_TTL`），冷启约 750ms、热调用约 150ms。

   为什么放在「按需」而不是解析期（owner 2026-12-18 裁定）：
   - 解析期是首屏路径，再加 0.7~1s 会顶到 axios 超时，收益与风险不成比例；
   - 更重要的是**产品语义**：猜测值一旦错配，污染的是账本（A 类记成 C 类、
     张冠李戴到同公司另一只产品），用户事后极难发现。放进「补码抽屉」里由
     用户逐条确认，用户有心理预期、也会更认真看；若解析期就默认填好，用户
     大致一扫就通过，漏网之鱼会被直接记进账本。

   故本函数**只产出候选**，绝不写回 ``symbol``：``confident=False`` 的候选
   连"建议"都不算，只是排序靠前的搜索结果。

   两路候选，同一套闸门
   --------------------
   1. **本地索引**（主路）：全表一次取回 + 首字桶，见上文成本说明；
   2. **东财联想**（兜底）：仅对本地**没猜出来**的名称补查
      （``adapters/eastmoney_fund_suggest.py``）。本地已有候选就不查——
      既省一次外部往返，也避免把权威性更低的联想结果混进本地结论。

   两路候选都过 :func:`_score_candidates`，闸门口径完全一致；东财一路
   **绝不抛出**、有总时长预算，第三方不可用只会让候选少几条，不会让抽屉打不开
   （owner 2026-12-18 明确要求：服务不可用不能打断导入流程）。

阈值标定（40 条真实别名真值，2026-12-18 实测）
-----------------------------------------------
- 覆盖：38/40 命中真值，**零错配**（精确级 16 + 猜测级补 22）；
- 三道闸门缺一不可：
  a. 份额类别一致（用户名带 A/C 尾巴时候选必须同尾巴）；
  b. **结构名前缀闸门** ≥ :data:`MIN_COMMON_PREFIX` 字——结构名只剥结构噪声
     （LOF / QDII / 发起式 / 交易型 / 基金），**不剥类型词**；否则
     「华夏债券A」与「华夏混合A」剥完类型词后归一成同一个串，闸门失效；
  c. 相似度 ≥ :data:`MIN_SCORE` 且与次优分差 ≥ :data:`MIN_GAP`——实测唯一
     的错配「南方中证500信息ETF联接A」→「南方中证500ETF联接A」分差仅 0.039，
     正是被这一条拦下的。

跨域约束（#1605）：Fund 属 market 域，Position / WatchlistItem 属 user 域，双库
不在同一库 —— 查询仍走「两步法」：先取 user 域 symbol 集合，再回 market 域用
`in_` / `ilike` 查。本模块的语句各自只碰一个域，不产生跨库 join。
"""

import difflib
import re
import threading
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Set, Tuple

from loguru import logger
from sqlalchemy import or_

from app.domains.funds.models import Fund
from app.domains.positions.models import Position
from app.domains.watchlist.models import WatchlistItem

#: 相似度算法沿用逐条版（仅长度差），SequenceMatcher 会改变既有导入结果，不动。
Scored = List[Tuple[int, str]]

#: 份额类别尾巴（A / C / E / I …，「C类」同义）。A/C 差一个字就是不同份额，
#: 混同会把用户引到错的份额上（#3625 同款教训）。
_CLASS_RE = re.compile(r'([A-Z])(?:类)?$')

#: **结构噪声**：不承载产品身份，可无条件剥离。
_STRUCTURAL_NOISE = ('(LOF)', 'LOF', '(QDII)', 'QDII', '发起式', '发起', '交易型', '基金')

#: **类型词**：只在相似度比较时剥离，**不参与前缀闸门**（理由见模块头闸门 b）。
_TYPE_NOISE = ('灵活配置', '联接', '债券', '混合', '股票', '指数', '主题', '行业')

#: 猜测阈值。三个值都由 40 条真值实测标定（零错配为硬约束）。
MIN_SCORE = 0.75
MIN_GAP = 0.15
MIN_COMMON_PREFIX = 4

#: 每个名称最多给几个候选（抽屉里展示前 3 条，再多用户也不会看）。
MAX_CANDIDATES = 3

#: 基金索引缓存 TTL（秒）。名称映射是低频变化数据：新基金最多晚 10 分钟可被猜中，
#: 换取的是一次 27k 行全表扫描只付一次。
INDEX_TTL = 600.0

#: 东财兜底：单次请求最多补查多少个名称。一次一条 HTTP，不做批量——
#: 补码抽屉里排在后面的产品用户未必处理，为它们多等十几秒不值得。
MAX_REMOTE_LOOKUPS = 20

#: 东财兜底的总时长预算（秒）。上游抖动时逐条 6s 超时会叠成分钟级，
#: 预算耗尽即停止补查，已拿到的候选照常返回。
REMOTE_BUDGET = 8.0

#: 索引缓存：(fetched_at, 首字桶)。进程级共享——名称→代码是全市场公开数据，
#: 不含任何家庭账本内容（`core/cache` 的数据分级红线在此同样适用）。
_index_cache: Optional[Tuple[float, Dict[str, List['_IndexEntry']]]] = None
_index_lock = threading.Lock()


def clean_fund_name(name: str) -> str:
    """基金名归一化：去噪词 / 全角括号归一 / 去所有空白。口径与 ParsingMixin 原私有方法一致。"""
    for word in ('LOF', 'ETF', '联接', '发起', '指数'):
        name = name.replace(word, '')
    name = name.replace('（', '(').replace('）', ')')
    return re.sub(r'\s+', '', name)


#: SQL 预筛时剥掉的份额类别尾巴（只用于**生成 pattern**，不参与正式比对）。
_CLASS_TAIL_RE = re.compile(r'[A-Z]$')
#: 与 `clean_fund_name` 同一份噪词清单（改口径时两处同步；守卫：测试已钉含噪词命中）。
_NAME_NOISE_WORDS = ('LOF', 'ETF', '联接', '发起', '指数')


def _candidate_needle(raw_name: str) -> str:
    """SQL 预筛用的核心串：取原名在**首个噪词之前**的骨架（无噪词时去份额尾巴）。

    WHY：清洗后的「易方达沪深300A」不是原名「易方达沪深300ETF联接A」的子串，
    直接拿 clean_input 做 ILIKE 永远查不到；取噪词前的「易方达沪深300」才是原名
    子串。无噪词短名（「易方达沪深300A」）去掉份额尾巴，才能命中含噪词的库内原名。
    只用于**放宽 SQL 预筛**（仍是一条 LIKE 条件对应一个名称），正式匹配仍以
    ``_matches`` 的清洗后比对为准，不靠 pattern 做最终判定。
    """
    text = raw_name.replace('（', '(').replace('）', ')')
    hit_positions = [text.find(word) for word in _NAME_NOISE_WORDS if word in text]
    if hit_positions:
        head = text[: min(hit_positions)]
        if len(head) >= 2:
            return head
    cleaned = clean_fund_name(raw_name)
    core = _CLASS_TAIL_RE.sub('', cleaned)
    return core if len(core) >= 2 else cleaned


def _matches(name: str, needle: str) -> bool:
    """名称命中的**双口径**：原名含 needle，或清洗后（去噪词）含 needle。

    为什么不能只查原名：账单名常带 `ETF联接` / `LOF` / `指数` 这类噪词，而
    ``clean_fund_name`` 会把它们从输入里剥掉——「易方达沪深300A」永远不是
    「易方达沪深300ETF联接A」的原名子串（2026-12-14 真库 000950/110020 错配的缺口）。
    候选侧同样清洗一次再比，既补回这类命中，又保持 A/C 份额类别不可混同：
    「易方达沪深300ETF联接C」清洗为「易方达沪深300C」，不含「…A」的 needle。
    """
    lower = needle.lower()
    if lower in name.lower():
        return True
    return lower in clean_fund_name(name).lower()


def _first_in(symbols: Set[str], candidates: Sequence[Tuple[str, str]], needle: str) -> Optional[str]:
    """在候选里按原表顺序取第一个「code ∈ symbols 且名称命中 needle」的代码。"""
    if not symbols:
        return None
    return next((code for code, name in candidates if code in symbols and name and _matches(name, needle)), None)


def match_funds_by_names(db, fund_names: Sequence[str]) -> Dict[str, Optional[str]]:
    """一次性把多个基金名匹配成代码（**精确级**，口径与逐条版逐字等价）。

    成本约束（改前先读）：本函数在解析期（首屏）调用，**固定 3 条 SQL**。
    不要为了提升命中率在这里加 LIKE 变体 / full_name 条件——实测耗时随 LIKE
    条件数线性增长（79 条件 764ms），那会把预览页顶穿 10s 超时（#3611）。
    要提升覆盖率请走 :func:`guess_funds_by_names`（按需触发，全表一次取回）。

    含噪词名称（ETF联接 / LOF / 指数 / 发起 …）的命中由「预筛 pattern 去份额尾巴
    ``_candidate_needle`` + 候选侧也清洗一次（``_matches``）」承担：仍是一条
    LIKE 条件对应一个名称，**不增加条件数**，只是把串放宽到原名里的骨架。

    Args:
        db: 路由会话（`_RoutingSessionMaker`），按表把查询发往 market / user 引擎。
        fund_names: 待匹配的产品名（可含重复，内部去重保序）。

    Returns:
        `{原始名称: 基金代码 或 None}`。None 表示三级都没命中 / 多个最佳并列放弃。
    """
    unique_names = list(dict.fromkeys(n for n in fund_names if n))
    if not unique_names:
        return {}

    # 清洗后可能为空串（纯噪词名），此时 pattern='%%' 全命中——与原实现一致。
    # pattern 用 _candidate_needle（取噪词前骨架 / 无噪词去份额尾巴），否则含噪词名称查不到原名。
    cleaned = [(name, clean_fund_name(name)) for name in unique_names]
    patterns = [f'%{_candidate_needle(name)}%' for name in unique_names]

    # 1 + 2. user 域 symbol 集合各取一次（旧实现是每条名称各取一次全表）
    holding: Set[str] = {s for (s,) in db.query(Position.symbol).filter(Position.symbol.isnot(None)).all()}
    watchlist: Set[str] = {s for (s,) in db.query(WatchlistItem.symbol).filter(WatchlistItem.symbol.isnot(None)).all()}

    # 3. market 域：一次 or_ 查回所有名称的候选（旧实现每条名称单独 limit(10)）
    candidates: List[Tuple[str, str]] = (
        db.query(Fund.fund_code, Fund.name).filter(or_(*[Fund.name.ilike(p) for p in patterns])).all()
    )

    result: Dict[str, Optional[str]] = {}
    for name, clean_input in cleaned:
        # 1. 持仓优先
        matched = _first_in(holding, candidates, clean_input)
        # 2. 自选
        if not matched:
            matched = _first_in(watchlist, candidates, clean_input)
        # 3. 全库：like 命中的前 10 条（候选已按原表顺序）按长度差选最佳
        if not matched:
            scored: Scored = []
            for code, raw_name in candidates:
                if raw_name and _matches(raw_name, clean_input):
                    scored.append((abs(len(clean_input) - len(clean_fund_name(raw_name))), code))
                if len(scored) == 10:
                    break
            if scored:
                scored.sort(key=lambda x: x[0])
                # 多个最佳匹配并列（长度差相同）→ 放弃自动匹配，口径不变。
                if not (len(scored) > 1 and scored[0][0] == scored[1][0]):
                    matched = scored[0][1]

        result[name] = matched

    return result


# ─────────────────────── 名称猜测（按需，不写回 symbol） ───────────────────────


@dataclass(frozen=True)
class NameGuess:
    """一条名称猜测候选。

    ``confident`` 只表示「这条建议的可信度够不够高」，**不表示可以直接落库**：
    所有猜测都必须经用户确认（owner 2026-12-18 裁定：猜测值二次确认、
    默认不勾选）。前端据此决定是「建议」样式还是普通候选样式。

    ``source`` 记录候选来自哪一路（``local`` 本地索引 / ``eastmoney`` 东财联想）。
    两路候选过的是**同一套闸门**（见 :func:`_score_candidates`），分值可比；
    这个字段只用于排查「为什么这条候选会出现」以及前端可选地做来源说明。
    """

    code: str
    name: str
    score: float
    gap: float
    confident: bool
    source: str = 'local'


#: 索引条目：``(code, 展示名, 结构名, 猜测键, 份额类别, 拼音简拼)``
_IndexEntry = Tuple[str, str, str, str, str, str]


def _squash(text: str) -> str:
    """全角括号归一 + 去掉全部空白与常见分隔符（括号本身保留给噪词匹配用）。"""
    return re.sub(r'[\s\-_·]', '', (text or '').replace('（', '(').replace('）', ')'))


def _split_class(name: str) -> Tuple[str, str]:
    """拆出份额类别尾巴：``'平安短债E'`` → ``('平安短债', 'E')``。"""
    text = _squash(name)
    match = _CLASS_RE.search(text)
    if match:
        return text[: match.start()], match.group(1)
    return text, ''


def _structural(name: str) -> str:
    """结构名：只剥**结构噪声**，保留类型词——这是前缀闸门的比较对象。

    不剥类型词的理由见模块头闸门 b：剥完「华夏债券A」与「华夏混合A」会归一成
    同一个串，闸门就拦不住跨类型错配了。
    """
    body, _cls = _split_class(name)
    for word in _STRUCTURAL_NOISE:
        body = body.replace(word, '')
    return body.replace('(', '').replace(')', '')


def _guess_key(name: str) -> str:
    """猜测键：结构名再剥类型词（**仅**用于相似度比较，不用于前缀闸门）。"""
    body = _structural(name)
    for word in _TYPE_NOISE:
        body = body.replace(word, '')
    return body


def _common_prefix_len(left: str, right: str) -> int:
    limit = min(len(left), len(right))
    idx = 0
    while idx < limit and left[idx] == right[idx]:
        idx += 1
    return idx


def _pinyin_abbr(name: str) -> str:
    """拼音简拼（账单里常见「易方达科润」这类简称，简拼能多兜住一类）。

    pypinyin 自带 3.2MB 词典，按 AGENTS.md 约定必须延迟导入；且**整串一次**调用，
    绝不逐字调用——逐字版实测把 27k 行的索引构建从 <1s 拖到 14s（2026-12-18 实测）。
    导入失败（极简部署未装）时返回空串，不阻断匹配。
    """
    try:
        from pypinyin import lazy_pinyin
    except Exception:  # noqa: BLE001 - 可选增强，缺了只是少一路命中
        return ''
    try:
        syllables = lazy_pinyin(name)
    except Exception as exc:  # noqa: BLE001
        logger.debug(f'拼音简拼生成失败（忽略）：{exc}')
        return ''
    return ''.join(s[0].upper() for s in syllables if s and s[0].isalnum())


def _read_fund_rows(db) -> List[Tuple[str, str, Optional[str], Optional[str]]]:
    """全表一次取回 ``(fund_code, name, full_name, pinyin_abbr)``——**1 条 SQL**，不带 LIKE。

    为什么全表而不是 LIKE：实测本机 27k 行取回 58~80ms，而 79 个 LIKE 条件要
    764ms（条件数线性增长）。远程库上全表是「一次往返 + 一次流式读」，
    LIKE 是「一次往返 + 全表逐行正则」，差距只会更大。

    ``pinyin_abbr`` 直接取**已落库的列**，不现算：`lazy_pinyin` 整串 27k 行要 10s、
    逐字调用要 14s（2026-12-18 实测），而该列当前只有 7.4% 有值——现算的代价
    与收益完全不成比例。有值就用，没值就当没有这一路信号。
    """
    return db.query(Fund.fund_code, Fund.name, Fund.full_name, Fund.pinyin_abbr).all()


def _build_index(rows) -> Dict[str, List[_IndexEntry]]:
    """候选行 → 首字桶索引（名称与全称各算一条；同 code 同结构名去重保序）。

    按**结构名首字**分桶是猜测级唯一的剪枝手段：不做剪枝时 40 个名称 × 27k 候选
    要 38s（SequenceMatcher 是 O(n·m)），分桶后 148ms（2026-12-18 实测）。
    首字不同必然过不了前缀闸门，故剪枝是无损的。
    """
    buckets: Dict[str, List[_IndexEntry]] = {}
    seen: Set[Tuple[str, str]] = set()
    for code, name, full_name, pinyin in rows:
        for display in (name, full_name):
            if not display:
                continue
            structural = _structural(display)
            if len(structural) < 3:
                continue
            guess_key = _guess_key(display)
            if len(guess_key) < 2:
                continue
            marker = (code, structural)
            if marker in seen:
                continue
            seen.add(marker)
            entry: _IndexEntry = (code, display, structural, guess_key, _split_class(display)[1], pinyin or '')
            buckets.setdefault(structural[0], []).append(entry)
    return buckets


def _fund_index(db) -> Dict[str, List[_IndexEntry]]:
    """取基金猜测索引（进程内缓存 + TTL）。索引是公开市场数据，不含账本内容。"""
    global _index_cache
    cached = _index_cache
    if cached and time.monotonic() - cached[0] < INDEX_TTL:
        return cached[1]
    with _index_lock:
        cached = _index_cache
        if cached and time.monotonic() - cached[0] < INDEX_TTL:
            return cached[1]
        started = time.time()
        buckets = _build_index(_read_fund_rows(db))
        _index_cache = (time.monotonic(), buckets)
        total = sum(len(items) for items in buckets.values())
        logger.info(f'基金名称猜测索引构建完成：{total} 条 / {len(buckets)} 桶，耗时 {time.time() - started:.2f}s')
        return buckets


def reset_fund_index_cache() -> None:
    """清空索引缓存（测试隔离用；生产无调用方）。"""
    global _index_cache
    with _index_lock:
        _index_cache = None


def _score_candidates(
    name: str,
    candidates: Sequence[_IndexEntry],
    source: str,
) -> List[NameGuess]:
    """把**任意一路**候选打分排序，产出至多 :data:`MAX_CANDIDATES` 条 :class:`NameGuess`。

    两路候选（本地索引 / 东财联想）**必须**走这同一个函数：闸门口径一旦分裂，
    就会出现「本地严、上游松」——同一只产品在有无本地收录时得到不同的置信结论。

    Args:
        name: 用户账单里的产品名。
        candidates: :data:`_IndexEntry` 列表（本地索引直接命中桶内条目，
            东财联想用 :func:`_entry_of` 现算成同形状）。
        source: 候选来源标记，写进 :class:`NameGuess`。

    Returns:
        按分数降序的候选；无候选过闸门时返回空列表。
    """
    structural_in = _structural(name)
    guess_key_in = _guess_key(name)
    class_in = _split_class(name)[1]
    if not structural_in or not guess_key_in:
        return []

    pinyin_in = ''
    scored: List[Tuple[float, str, str]] = []
    for code, display, structural, guess_key, cls, pinyin in candidates:
        if class_in and cls != class_in:
            continue  # 闸门 a：用户名带 A/C 尾巴时，候选必须同尾巴
        if _common_prefix_len(structural_in, structural) < MIN_COMMON_PREFIX:
            continue  # 闸门 b：防「华夏债券A」被「华夏混合A」吃掉
        ratio = difflib.SequenceMatcher(None, guess_key_in, guess_key).ratio()
        if ratio < MIN_SCORE and pinyin:
            # 拼音兜底：账单写简称（「易方达科润」）时中文相似度不够，简拼能命中。
            # 打 0.95 折是刻意的：简拼碰撞概率高于中文全名，同等相似度下让中文优先。
            if not pinyin_in:
                pinyin_in = _pinyin_abbr(name)
            if pinyin_in:
                ratio = max(ratio, difflib.SequenceMatcher(None, pinyin_in, pinyin).ratio() * 0.95)
        if ratio >= MIN_SCORE:
            scored.append((ratio, code, display))
    if not scored:
        return []

    scored.sort(key=lambda item: (-item[0], item[1]))
    # 闸门 c 的分差基准是**全部**过闸候选里的次优分，不是「前 3 条里的次优」：
    # 否则第 3 名开外的强竞争者会让榜首显得很确定（实际并列）。
    second = scored[1][0] if len(scored) > 1 else 0.0
    out: List[NameGuess] = []
    for idx, (ratio, code, display) in enumerate(scored[:MAX_CANDIDATES]):
        gap = round(ratio - second, 3)
        out.append(
            NameGuess(
                code=code,
                name=display,
                score=round(ratio, 3),
                gap=gap,
                confident=(idx == 0 and gap >= MIN_GAP),
                source=source,
            )
        )
    return out


def _entry_of(code: str, display: str) -> Optional[_IndexEntry]:
    """把一条裸候选 ``(code, name)`` 补齐成 :func:`_score_candidates` 要的形状。

    过短的结构名 / 猜测键直接返回 None：它们必然过不了前缀闸门，提前丢弃
    省掉一次 SequenceMatcher。拼音留空——上游候选没有简拼列，现算 27k 行的
    代价与收益不成比例（本地索引同理，见 :func:`_read_fund_rows`）。
    """
    structural = _structural(display)
    if len(structural) < MIN_COMMON_PREFIX:
        return None
    guess_key = _guess_key(display)
    if len(guess_key) < 2:
        return None
    return (code, display, structural, guess_key, _split_class(display)[1], '')


def _guess_one(name: str, buckets: Dict[str, List[_IndexEntry]]) -> List[NameGuess]:
    """单名称猜测（本地索引一路）：份额类别 → 前缀闸门 → 相似度 → 分差判置信。"""
    structural_in = _structural(name)
    pool = buckets.get(structural_in[0], ()) if structural_in else ()
    return _score_candidates(name, pool, source='local')


def guess_funds_by_names(db, fund_names: Sequence[str], *, allow_remote: bool = True) -> Dict[str, List[NameGuess]]:
    """按名称给出**候选列表**（供补码抽屉展示，绝不写回 ``symbol``）。

    与 :func:`match_funds_by_names` 的分工：本函数**不在解析期调用**，由前端在
    「代码未匹配」分区按需触发。原因见模块头「为什么放在按需」——解析期加不起
    这 0.7~1s，且猜测值必须由用户逐条确认。

    两路候选（顺序固定，判据同一套）：
    1. **本地索引**：全表一次取回 + 首字桶，索引缓存命中时 ≈ 150ms / 40 个名称；
    2. **东财联想**：仅对本地**没有候选**的名称补查（见 :func:`_remote_guesses`），
       用来兜「库内还没收录 / 名称差异过大」那一类。

    东财是**兜底而非并列**：本地已有候选就不查，既省掉一次外部往返，
    也避免把一份权威性更低的联想结果混进本地结论里。

    Args:
        db: 路由会话。
        fund_names: 待猜测的产品名（可含重复，内部去重保序）。
        allow_remote: 是否允许东财兜底。**端点走默认 True**；本地闸门的单测传
            False，把外部依赖挡在断言之外（否则闸门测试会被上游联想结果污染，
            且单元测试不该联网）。

    Returns:
        `{原始名称: [NameGuess, ...]}`；完全无候选的名称不出现在返回值里
        （调用方按「无建议」处理，与「猜不出来」同义）。
    """
    unique_names = list(dict.fromkeys(n for n in fund_names if n))
    if not unique_names:
        return {}
    buckets = _fund_index(db)

    result: Dict[str, List[NameGuess]] = {}
    missing: List[str] = []
    for name in unique_names:
        local = _guess_one(name, buckets) if buckets else []
        if local:
            result[name] = local
        else:
            missing.append(name)

    if missing and allow_remote:
        for name, remote in _remote_guesses(missing).items():
            result[name] = remote
    return result


def _remote_guesses(names: Sequence[str]) -> Dict[str, List[NameGuess]]:
    """东财联想兜底：只给**本地没猜出来**的名称补查，失败即返回空。

    三个成本约束（改动前先读）：
    - **条数上限** :data:`MAX_REMOTE_LOOKUPS`：一次一条 HTTP，不做批量；
      200 个名称全查会拖到十几秒，而补码抽屉里排在后面的产品用户也未必处理；
    - **总时长预算** :data:`REMOTE_BUDGET`：上游抖动时逐条 6s 超时会叠成分钟级，
      预算耗尽即停止补查，已拿到的候选照常返回；
    - **绝不抛出**：适配器内部已吞掉所有异常，此处再兜一层，
      保证「第三方不可用」不会变成「补码抽屉打不开」。
    """
    if not names:
        return {}

    from app.services.adapters.eastmoney_fund_suggest import search_funds_by_name

    out: Dict[str, List[NameGuess]] = {}
    deadline = time.monotonic() + REMOTE_BUDGET
    for name in list(names)[:MAX_REMOTE_LOOKUPS]:
        if time.monotonic() >= deadline:
            logger.info(f'东财兜底补查预算耗尽，剩余 {len(names)} 个名称不再查询')
            break
        try:
            rows = search_funds_by_name(name)
        except Exception as exc:  # noqa: BLE001 - 兜底通道，异常即「无候选」
            logger.warning(f'东财兜底补查异常（忽略）：{name} / {exc}')
            continue
        entries = [entry for entry in (_entry_of(r['code'], r['name']) for r in rows) if entry]
        if not entries:
            continue
        guesses = _score_candidates(name, entries, source='eastmoney')
        if guesses:
            out[name] = guesses
    return out
