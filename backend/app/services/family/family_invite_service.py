# -*- coding: utf-8 -*-
"""家庭成员邮箱邀请（#2599）。

## 口径

- **邀请 = 预建 `users` 行（`supabase_id IS NULL`）+ `family_members` 行并绑定**：
  成员档案是「这笔钱是谁的」，登录账号是「谁能进 App」；邮箱邀请把两者打通；
- **首次登录认领**在 `domains/users/identity.py` 的 `provision`：按邮箱找到
  `supabase_id IS NULL` 的预建行，回填 `supabase_id` 并保留邀请时设定的
  家庭 / 权限角色 / 昵称，不新建行；
- **认领前不可登录**：鉴权只按 `supabase_id` 匹配（预建行为 NULL ⇒ 匹配不到）；
  别的邮箱登录也不会命中它（`provision` 只在邮箱一致时认领）；
- **邮箱全局唯一**：同一邮箱重复邀请 / 已是已有账号的邮箱，一律 400 可读错误。

本模块放独立文件而非塞进 `family_member_service.py`：后者已在服务体量基线冻结
（226 行，只减不增），邀请与账号预建属于另一件事（#2599），不是成员档案 CRUD。
"""

import re

from loguru import logger
from sqlalchemy import func

from app.domains.families.models import FamilyMember
from app.domains.users.identity import UserIdentity
from app.domains.users.models import ROLE_MEMBER, User
from app.services.family.family_member_service import (
    FamilyMemberError,
    _validate_name,
    _validate_role,
    member_to_dict,
)

EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')


def normalize_invite_email(raw) -> str:
    """邀请邮箱归一（小写去空白）并做基本格式校验。"""
    email = str(raw or '').strip().lower()
    if not email or not EMAIL_RE.match(email) or len(email) > 200:
        raise FamilyMemberError('请输入有效的邮箱地址', 400, 2006)
    return email


def account_fields(user: User | None) -> dict:
    """成员档案附带的登录账号信息（列表 / 邀请响应共用）。"""
    if user is None:
        return {'email': None, 'account_status': None}
    return {
        'email': user.email,
        'account_status': 'claimed' if user.supabase_id else 'pending',
    }


def enrich_members_with_account(db, family_id: int, items: list[dict]) -> list[dict]:
    """批量给成员档案贴 `email` / `account_status`（一次查询，避免 N+1）。"""
    user_ids = [item['user_id'] for item in items if item.get('user_id') is not None]
    if not user_ids:
        return [{**item, **account_fields(None)} for item in items]
    users = db.query(User).filter(User.id.in_(user_ids), User.family_id == family_id).all()
    by_id = {u.id: u for u in users}
    return [{**item, **account_fields(by_id.get(item.get('user_id')))} for item in items]


def invite_member(
    db,
    family_id: int,
    *,
    email: str,
    name: str,
    role: str = 'other',
) -> dict:
    """按邮箱邀请成员：预建未认领账号 + 成员档案并绑定。

    返回成员档案（含 `email` / `account_status='pending'`）。
    """
    clean_email = normalize_invite_email(email)
    clean_name = _validate_name(name)
    clean_role = _validate_role(role)

    existing = db.query(User).filter(func.lower(User.email) == clean_email).order_by(User.id.asc()).first()
    if existing is not None:
        if existing.family_id == family_id and existing.supabase_id is None:
            raise FamilyMemberError('该邮箱已邀请，等待对方首次登录认领', 400, 2007)
        raise FamilyMemberError('该邮箱已存在账号，请换一个邮箱', 400, 2008)

    username = UserIdentity._available_username(db, clean_email.split('@')[0])
    user = User(
        supabase_id=None,
        family_id=family_id,
        username=username,
        nickname=clean_name,
        email=clean_email,
        role=ROLE_MEMBER,
        is_active=1,
    )
    db.add(user)
    db.flush()

    member = FamilyMember(
        family_id=family_id,
        name=clean_name,
        role=clean_role,
        user_id=user.id,
        is_active=True,
    )
    db.add(member)
    db.flush()
    db.refresh(member)
    logger.info(f'[OK] 家庭邀请成员：{clean_name} <{clean_email}>（family_id={family_id}, user_id={user.id}）')
    return {**member_to_dict(member, 0), **account_fields(user)}
