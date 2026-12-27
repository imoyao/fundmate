# -*- coding: utf-8 -*-
"""家庭成员邮箱邀请 + 首次登录认领回归网（#2599）。"""

from sqlalchemy import func

from app.domains.families.models import FamilyMember
from app.domains.users.identity import UserIdentity
from app.domains.users.models import ROLE_MEMBER, User

INVITE_URL = '/api/families/members/profiles/invite/'


def _claims(sub: str, email: str, username: str | None = None):
    return {
        'sub': sub,
        'email': email,
        'user_metadata': {'username': username} if username else {},
    }


def _invite(client, **body):
    payload = {'name': '老婆', 'role': 'spouse', 'email': 'wife@example.com'}
    payload.update(body)
    return client.post(INVITE_URL, json=payload)


class TestInviteMember:
    def test_invite_prebuilds_user_and_links_member(self, client, db):
        resp = _invite(client)
        assert resp.status_code == 201, resp.get_json()
        data = resp.get_json()['data']
        assert data['name'] == '老婆'
        assert data['role_label'] == '配偶'
        assert data['email'] == 'wife@example.com'
        assert data['account_status'] == 'pending'
        assert data['user_id'] is not None

        user = db.query(User).filter_by(id=data['user_id']).one()
        assert user.supabase_id is None  # 认领前未绑定 Supabase 身份
        assert user.email == 'wife@example.com'  # 归一成小写
        assert user.family_id == 1
        assert user.role == ROLE_MEMBER
        assert user.nickname == '老婆'

        member = db.query(FamilyMember).filter_by(id=data['id']).one()
        assert member.user_id == user.id
        assert member.family_id == 1

        listed = client.get('/api/families/members/profiles/').get_json()['data']
        row = next(item for item in listed if item['id'] == data['id'])
        assert row['email'] == 'wife@example.com'
        assert row['account_status'] == 'pending'

    def test_duplicate_invite_same_email_is_readable_400(self, client, db):
        assert _invite(client).status_code == 201
        again = _invite(client, name='别名', email='WIFE@Example.com')
        assert again.status_code == 400
        body = again.get_json()
        assert '已邀请' in body['message']
        assert db.query(func.count(User.id)).filter(User.email == 'wife@example.com').scalar() == 1

    def test_invite_existing_account_email_is_rejected(self, client, db):
        db.add(
            User(
                supabase_id='existing-sub',
                family_id=1,
                username='existing',
                nickname='已有用户',
                email='taken@example.com',
                role=ROLE_MEMBER,
                is_active=1,
            )
        )
        db.commit()
        resp = _invite(client, email='taken@example.com')
        assert resp.status_code == 400
        assert '已存在账号' in resp.get_json()['message']

    def test_invite_invalid_email_is_rejected(self, client, db):
        resp = _invite(client, email='not-an-email')
        assert resp.status_code in (400, 422)
        assert db.query(FamilyMember).filter_by(name='老婆').count() == 0

    def test_invite_is_admin_only(self, client, db):
        """viewer 不能邀请成员（沿用成员档案写操作 admin-only）。"""
        from app.domains.families.models import Family

        db.add(Family(id=2, name='别家'))
        viewer = User(
            supabase_id='viewer-sub',
            family_id=1,
            username='viewer1',
            nickname='只读',
            email='viewer1@example.com',
            role='viewer',
            is_active=1,
        )
        db.add(viewer)
        db.commit()
        resp = client.post(
            INVITE_URL,
            json={'name': '老婆', 'role': 'spouse', 'email': 'wife2@example.com'},
            headers={'X-User-Id': str(viewer.id)},
        )
        assert resp.status_code == 403


class TestFirstLoginClaim:
    def test_first_login_claims_prebuilt_user_without_new_row(self, client, db):
        data = _invite(client, name='老婆', role='spouse', email='Wife@Example.com').get_json()['data']
        user_id = data['user_id']
        total_before = db.query(func.count(User.id)).scalar()

        claimed = UserIdentity.provision(db, _claims('sub-wife', 'wife@example.com', username='ignored'))
        assert claimed.id == user_id
        assert claimed.supabase_id == 'sub-wife'
        # 邀请时设定的家庭 / 权限角色 / 昵称保持不变
        assert claimed.family_id == 1
        assert claimed.role == ROLE_MEMBER
        assert claimed.nickname == '老婆'
        assert db.query(func.count(User.id)).scalar() == total_before

        member = db.query(FamilyMember).filter_by(id=data['id']).one()
        assert member.user_id == claimed.id

    def test_prebuilt_row_cannot_be_matched_by_supabase_id_before_claim(self, db):
        user = User(
            supabase_id=None,
            family_id=1,
            username='invited_only',
            nickname='待认领',
            email='invited@example.com',
            role=ROLE_MEMBER,
            is_active=1,
        )
        db.add(user)
        db.commit()
        assert UserIdentity.get_by_supabase_id(db, 'any-sub') is None

    def test_other_email_login_cannot_steal_prebuilt_row(self, client, db):
        data = _invite(client, email='invited@example.com').get_json()['data']
        prebuilt_id = data['user_id']
        total_before = db.query(func.count(User.id)).scalar()

        other = UserIdentity.provision(db, _claims('sub-other', 'other@example.com'))
        assert other.id != prebuilt_id
        assert other.supabase_id == 'sub-other'
        assert db.query(func.count(User.id)).scalar() == total_before + 1
        prebuilt = db.query(User).filter_by(id=prebuilt_id).one()
        assert prebuilt.supabase_id is None  # 预建行未被顶替

    def test_login_without_prebuilt_still_jit_provisions(self, db):
        user = UserIdentity.provision(db, _claims('sub-new', 'new@example.com'))
        assert user.supabase_id == 'sub-new'
        assert user.email == 'new@example.com'
