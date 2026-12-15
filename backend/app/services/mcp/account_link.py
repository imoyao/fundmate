# -*- coding: utf-8 -*-
"""账户绑定（#3315 阶段②）：上游账户 ↔ 本地账本的持久关联与权威方向推导。

为什么独立成模块而不进 sync_flow：绑定是**状态管理**（建、改、查），同步是
**流程编排**（拉取、判定、留痕）——sync_flow 已经贴着上限，且绑定的真相
（唯一键 upsert 语义、组→权威方向默认）在阶段③④还要被差异报告与流水草案
直接消费，收口在这里一处定义。

用户拍板的口径（2026-11-28）：
- 绑定粒度 = ledger（本地记账最小自洽单元）；
- 权威方向按组默认：自动账户（真实交易在上游）→ ``upstream``；
  手动账户（上游手工建、本地可能记得更细）→ ``local``。
"""

from typing import Any, Dict, List, Optional

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm.exc import NoResultFound

from app.core.database import user_session
from app.domains.ledgers.models import Ledger
from app.domains.users.models import User
from app.models.mcp_account_link import AUTHORITIES, McpAccountLink

# ACCOUNT_GROUPS 单一真相在 sync_flow（组清单随上游契约定义在那里）；这里反向
# 引用会成环（sync_flow 的 run_sync 要调本模块的 bind），故用惰性 import。


class BindError(ValueError):
    """绑定请求不合法（组未知 / ledger 不属于用户家庭）。视图层转 422。"""


#: 账户组 → 权威方向默认值。证券/两融/爱基金是真实账户（交易在上游），
#: 手工券商/手工基金是上游侧手工组合（本地为准）。键必须 ⊆ ACCOUNT_GROUPS。
AUTHORITY_BY_GROUP: Dict[str, str] = {
    'fund_key': 'upstream',
    'rzrq_fund_key': 'upstream',
    'cust_id': 'upstream',
    'manual_id': 'local',
    'fund_id': 'local',
    # 连接器（如天天基金只读账户）：真实交易发生在上游，权威方向为 upstream
    'connector': 'upstream',
}


def ledger_belongs_to_user(user_id: int, ledger_id: int) -> bool:
    """ledger 必须属于用户所在家庭（防跨家庭指认落点）。

    公开而非私有（D140）：账本详情页的同步概况也要做同一道校验，且**不能**用
    「绑定表里查不到」来代替——未绑定与越权是两件事，前者是正常空态、后者必须 404。
    """
    with user_session() as db:
        user = db.get(User, user_id)
        if user is None or not user.family_id:
            return False
        row = (
            db.query(Ledger.id)
            .filter(
                Ledger.id == ledger_id,
                Ledger.family_id == user.family_id,
            )
            .first()
        )
        return row is not None


def ensure_bindable(user_id: int, group: str, ledger_id: int) -> str:
    """校验「这个账户组 + 这个落点」能不能绑，返回该组的权威方向。

    校验与写入分开是必须的：异步化之后 POST 要在**建任务之前**就给出 422
    ——否则用户得等一轮轮询才知道账本选错了；worker 里仍会再校验一次
    （任务落库到真正执行之间有窗口，不能把「建任务时的校验」当成事实）。

    Raises:
        BindError: 组未知 / 组没有权威方向 / ledger 越权（不属于用户家庭）/ id 非法。
    """
    if not isinstance(ledger_id, int) or ledger_id <= 0:
        raise BindError('落点账本无效，请重新选择')

    from app.services.mcp.sync_flow import ACCOUNT_GROUPS  # noqa: PLC0415 - 避免循环导入

    if group not in ACCOUNT_GROUPS:
        raise BindError(f'未知的账户类型（{group}），无法绑定')
    if group not in AUTHORITY_BY_GROUP:
        # ACCOUNT_GROUPS 新增组而本映射没跟上时 fail closed，不猜方向
        raise BindError(f'账户类型（{ACCOUNT_GROUPS[group][0]}）暂未定义权威方向，无法绑定')
    if not ledger_belongs_to_user(user_id, ledger_id):
        raise BindError('落点账本不存在或不属于当前家庭')
    return AUTHORITY_BY_GROUP[group]


def _upsert_link(
    db,
    *,
    user_id: int,
    provider: str,
    group: str,
    upstream_account_id: str,
    ledger_id: int,
    authority: str,
) -> None:
    """唯一键上原子 upsert（改绑 = 覆盖落点与权威方向）。

    为什么不能用「先 SELECT 再 INSERT」（此处原来的写法，2026-11-29 实测 500）：
    两个并发请求都读到「不存在」，后到的 INSERT 撞唯一键抛 IntegrityError ⇒ 未捕获
    ⇒ 500，而 500 响应没有 ``message``，前端只能显示兜底文案「同步失败，请稍后重试」，
    真因（唯一键冲突）在界面上完全不可见。异步化把并发窗口压小了，但**不能靠调度
    保证没有并发**（同一账户多标签页 / 重试），所以落点必须原子。

    走 ``ON CONFLICT DO UPDATE`` 而不是 ``INSERT OR REPLACE``：后者是删行再插，
    会换掉主键、把 ``created_at``（绑定建立时间）一起重置，历史语义就没了。
    """
    values = {
        'user_id': user_id,
        'provider': provider,
        'account_group': group,
        'upstream_account_id': upstream_account_id,
        'ledger_id': ledger_id,
        'authority': authority,
    }
    keys = ['user_id', 'provider', 'account_group', 'upstream_account_id']
    table_insert = pg_insert if db.get_bind().dialect.name == 'postgresql' else sqlite_insert
    stmt = table_insert(McpAccountLink).values(**values)
    db.execute(
        stmt.on_conflict_do_update(
            index_elements=keys,
            set_={'ledger_id': ledger_id, 'authority': authority},
        )
    )


def bind(
    user_id: int,
    provider: str,
    group: str,
    upstream_account_id: str,
    ledger_id: int,
) -> Dict[str, Any]:
    """建立/更新绑定（唯一键 upsert：改绑 = 覆盖落点，权威方向重推导）。

    Raises:
        BindError: 组未知 / ledger 越权（不属于用户家庭）/ ledger_id 非法。
    """
    authority = ensure_bindable(user_id, group, ledger_id)
    ledger_name: Optional[str] = None
    with user_session() as db:
        try:
            _upsert_link(
                db,
                user_id=user_id,
                provider=provider,
                group=group,
                upstream_account_id=upstream_account_id,
                ledger_id=ledger_id,
                authority=authority,
            )
            # 名字随绑定返回（同步结果页展示落点），不回读第二趟
            ledger = db.get(Ledger, ledger_id)
            ledger_name = ledger.name if ledger is not None else None
            # 提交语义照 sync_flow._write_audit：非请求上下文（job / 测试 / CLI）
            # 里 user_session 只关闭不提交，必须在这里补 commit，否则绑定静默丢失
            from flask import has_request_context  # noqa: PLC0415

            if not has_request_context():
                db.commit()
        except Exception:
            db.rollback()
            raise
    return {
        'group': group,
        'upstream_account_id': upstream_account_id,
        'ledger_id': ledger_id,
        'ledger_name': ledger_name,
        'authority': authority,
    }


def unbind(user_id: int, provider: str, group: str, upstream_account_id: str) -> bool:
    """解除绑定；不存在时返回 False（幂等，前端不用先查再删）。"""
    with user_session() as db:
        deleted = (
            db.query(McpAccountLink)
            .filter(
                McpAccountLink.user_id == user_id,
                McpAccountLink.provider == provider,
                McpAccountLink.account_group == group,
                McpAccountLink.upstream_account_id == upstream_account_id,
            )
            .delete()
        )
        from flask import has_request_context  # noqa: PLC0415

        if not has_request_context():
            db.commit()
    return bool(deleted)


def links_for(user_id: int, provider: str) -> Dict[str, Dict[str, Any]]:
    """该 provider 的全部绑定，键 = ``f'{group}:{upstream_account_id}'``。

    同名 ledger 反查（名称给向导展示「已绑定到 XX」）；ledger 被删时
    ``ledger_name`` 为 None（FK CASCADE 兜底，正常不会出现，防御不留悬空名）。
    """
    rows: List[McpAccountLink] = []
    with user_session() as db:
        links = (
            db.query(McpAccountLink)
            .filter(McpAccountLink.user_id == user_id, McpAccountLink.provider == provider)
            .all()
        )
        ledger_ids = {link.ledger_id for link in links}
        names: Dict[int, str] = {}
        if ledger_ids:
            try:
                ledgers = db.query(Ledger).filter(Ledger.id.in_(ledger_ids)).all()
                names = {ledger.id: ledger.name for ledger in ledgers}
            except NoResultFound:  # pragma: no cover - 防御分支
                names = {}
        rows = links
    result: Dict[str, Dict[str, Any]] = {}
    for link in rows:
        result[f'{link.account_group}:{link.upstream_account_id}'] = {
            'ledger_id': link.ledger_id,
            'ledger_name': names.get(link.ledger_id),
            'authority': link.authority,
        }
    return result


def list_links(user_id: int, provider: str) -> List[Dict[str, Any]]:
    """绑定列表（面向展示）：一条 = 上游账户 ↔ 本地账本。

    与 ``links_for`` 的分工：那个是给向导做 ``group:id`` 速查的 dict；这个是给
    「连接详情 → 账本绑定」区块用的，必须保留 ``group`` / ``upstream_account_id``
    两个字段本身（前端要画「账户 → 账本」两列），并带 ``updated_at`` 让人看出
    这条绑定是什么时候建立的——绑错了账本时，这是唯一的线索。
    """
    from app.services.mcp.sync_flow import ACCOUNT_GROUPS  # noqa: PLC0415 - 避免循环导入

    with user_session() as db:
        links = (
            db.query(McpAccountLink)
            .filter(McpAccountLink.user_id == user_id, McpAccountLink.provider == provider)
            .order_by(McpAccountLink.updated_at.desc(), McpAccountLink.id.desc())
            .all()
        )
        names: Dict[int, str] = {}
        ledger_ids = {link.ledger_id for link in links if link.ledger_id}
        if ledger_ids:
            ledgers = db.query(Ledger).filter(Ledger.id.in_(ledger_ids)).all()
            names = {ledger.id: ledger.name for ledger in ledgers}
        rows = [
            {
                'group': link.account_group,
                'group_label': ACCOUNT_GROUPS.get(link.account_group, (link.account_group, ''))[0],
                'upstream_account_id': link.upstream_account_id,
                'ledger_id': link.ledger_id,
                'ledger_name': names.get(link.ledger_id),
                'authority': link.authority,
                'updated_at': link.updated_at.isoformat() if link.updated_at else None,
            }
            for link in links
        ]
    return rows


def authority_for(user_id: int, provider: str, group: str, upstream_account_id: str) -> str:
    """读一条绑定的权威方向（阶段④差异报告的输入）；未绑定为空串。"""
    with user_session() as db:
        link = (
            db.query(McpAccountLink)
            .filter(
                McpAccountLink.user_id == user_id,
                McpAccountLink.provider == provider,
                McpAccountLink.account_group == group,
                McpAccountLink.upstream_account_id == upstream_account_id,
            )
            .first()
        )
        if link is None:
            return ''
        assert link.authority in AUTHORITIES  # noqa: S101 - 防脏数据
        return link.authority
