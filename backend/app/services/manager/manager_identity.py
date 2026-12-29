# -*- coding: utf-8 -*-
"""基金经理自然人身份：同名候选 + 人工确认（#4197）。

## 硬约束（改之前先读）

- **同名绝不自动合并**。``managers`` 按 (姓名 × 公司) 分行，同名跨公司会裂成多行；本模块
  **只**在「全库该姓名仅一行」时自动确认（自身即唯一一人，不存在歧义）；同名多行一律
  落 ``manager_identity_candidates``（``status='pending'``），``managers.person_id`` 保持
  ``NULL`` —— 任何读路径不得把 NULL 猜成同一个人。
- **评分不是判据**。``score`` 只用于人工审阅时的排序，即使 1.0 也不会自动确认；确认只能
  由人经 ``confirm``（或 CLI）触发，并写 ``manager_identity_audits`` 留痕。
- **裁决留痕 append-only**：confirm / reject / conflict / bootstrap 都写审计行，不改旧行。
- **确认会同步任职段**：``managers.person_id`` 绑定后，把该 mgr 名下 ``manager_stints``
  的 ``person_id`` 一并更新（否则身份层有了、段还挂在 NULL 上）。

## 证据字段（写入 candidate.evidence）

``same_company`` / ``shared_funds``（来自 ``manager_fund_history`` 的交集）/ ``overlapping``
（两行现公司任期时间重叠 ⇒ 更像同名不同人，标 ``conflict_signal``）。都是**信号**，不是结论。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from sqlalchemy.orm import Session

from app.core.time_utils import now_shanghai
from app.domains.funds.models import (
    FundCompany,
    Manager,
    ManagerFundHistory,
    ManagerIdentityAudit,
    ManagerIdentityCandidate,
    ManagerPerson,
    ManagerStint,
)

STATUS_PENDING = 'pending'
STATUS_CONFIRMED = 'confirmed'
STATUS_REJECTED = 'rejected'


def group_key_for(name: str, mgr_codes: Sequence[str]) -> str:
    """候选组幂等签名：姓名 + 排序后的 mgr_code 列表（组员变化即视为新组）。"""
    codes = sorted({str(c).strip() for c in mgr_codes if str(c or '').strip()})
    return f'{name}|' + ','.join(codes)


def _company_names(db: Session) -> Dict[int, str]:
    return {cid: (name or '') for cid, name in db.query(FundCompany.id, FundCompany.name).all()}


def _history_funds_by_mgr(db: Session, mgr_ids: Sequence[int]) -> Dict[int, set]:
    out: Dict[int, set] = {int(i): set() for i in mgr_ids}
    if not mgr_ids:
        return out
    rows = (
        db.query(ManagerFundHistory.mgr_id, ManagerFundHistory.fund_code)
        .filter(ManagerFundHistory.mgr_id.in_(list(mgr_ids)))
        .all()
    )
    for mgr_id, code in rows:
        if mgr_id and code:
            out.setdefault(int(mgr_id), set()).add(str(code))
    return out


def _stint_windows(db: Session, mgr_ids: Sequence[int]) -> Dict[int, List[Tuple[Optional[Any], Optional[Any]]]]:
    out: Dict[int, List[Tuple[Optional[Any], Optional[Any]]]] = {int(i): [] for i in mgr_ids}
    if not mgr_ids:
        return out
    rows = (
        db.query(ManagerStint.mgr_id, ManagerStint.start_date, ManagerStint.end_date, ManagerStint.is_current)
        .filter(ManagerStint.mgr_id.in_(list(mgr_ids)))
        .all()
    )
    for mgr_id, start, end, is_current in rows:
        out.setdefault(int(mgr_id), []).append((start, None if is_current else end))
    return out


def _windows_overlap(
    a: List[Tuple[Optional[Any], Optional[Any]]], b: List[Tuple[Optional[Any], Optional[Any]]]
) -> bool:
    """两组区间是否有交集（``None`` 端点按无限处理；任一端缺失无法判 ⇒ 不当作重叠）。"""
    for a_start, a_end in a:
        for b_start, b_end in b:
            if a_start is None or b_start is None:
                continue
            left = max(a_start, b_start)
            right_a = a_end or _DATE_MAX
            right_b = b_end or _DATE_MAX
            if left <= min(right_a, right_b):
                return True
    return False


_DATE_MAX = date(9999, 12, 31)


def _build_evidence(
    db: Session,
    name: str,
    managers: List[Manager],
    company_names: Dict[int, str],
    history_funds: Dict[int, set],
    windows: Dict[int, List[Tuple[Optional[Any], Optional[Any]]]],
) -> Dict[str, Any]:
    companies = [m.company_id for m in managers if m.company_id is not None]
    same_company = len(companies) != len(set(companies))
    sets = [history_funds.get(int(m.id), set()) for m in managers]
    shared = sorted(set.intersection(*sets)) if len(sets) >= 2 else []
    overlap = False
    for i in range(len(managers)):
        for j in range(i + 1, len(managers)):
            if _windows_overlap(windows.get(int(managers[i].id), []), windows.get(int(managers[j].id), [])):
                overlap = True
    notation = [
        {
            'mgr_code': m.mgr_code,
            'company_id': m.company_id,
            'company_name': company_names.get(m.company_id, '') if m.company_id else None,
            'appointment_date': m.appointment_date.isoformat() if m.appointment_date else None,
            'person_id': m.person_id,
        }
        for m in managers
    ]
    return {
        'name': name,
        'managers': notation,
        'same_company': same_company,
        'shared_funds': shared,
        'overlapping': overlap,
        'conflict_signal': bool(overlap and len(sets) >= 2 and not shared),
    }


def score_evidence(evidence: Dict[str, Any]) -> float:
    """证据 → 0~1 相似度分（**仅用于人工排序**，不得作为自动合并依据）。"""
    score = 0.1
    if evidence.get('same_company'):
        score += 0.25
    if evidence.get('shared_funds'):
        score += 0.35
    if evidence.get('overlapping'):
        score -= 0.2
    elif evidence.get('managers') and any(m.get('company_id') for m in evidence['managers']):
        score += 0.2
    return round(max(0.0, min(1.0, score)), 2)


def _assign_person(db: Session, person: ManagerPerson, managers: Iterable[Manager]) -> int:
    """把 managers 绑到 person，并同步它们名下任职段的 person_id；返回同步的段数。"""
    mgr_ids: List[int] = []
    for mgr in managers:
        if mgr.person_id != person.id:
            mgr.person_id = person.id
        mgr_ids.append(int(mgr.id))
    if not mgr_ids:
        return 0
    stints = db.query(ManagerStint).filter(ManagerStint.mgr_id.in_(mgr_ids)).all()
    count = 0
    for stint in stints:
        if stint.person_id != person.id:
            stint.person_id = person.id
            count += 1
    return count


def _add_audit(
    db: Session,
    action: str,
    *,
    actor: str,
    note: Optional[str] = None,
    candidate_id: Optional[int] = None,
    payload: Optional[Dict[str, Any]] = None,
) -> None:
    db.add(
        ManagerIdentityAudit(
            candidate_id=candidate_id,
            action=action,
            actor=actor,
            note=note,
            payload=payload,
        )
    )


def _upsert_candidate(
    db: Session,
    name: str,
    managers: List[Manager],
    evidence: Dict[str, Any],
    stats: Dict[str, int],
) -> ManagerIdentityCandidate:
    key = group_key_for(name, [m.mgr_code or '' for m in managers])
    score = score_evidence(evidence)
    codes = sorted({m.mgr_code for m in managers if m.mgr_code})
    row = db.query(ManagerIdentityCandidate).filter(ManagerIdentityCandidate.group_key == key).first()
    if row is None:
        row = ManagerIdentityCandidate(
            group_key=key,
            name=name,
            mgr_codes=codes,
            evidence=evidence,
            score=score,
            status=STATUS_PENDING,
        )
        db.add(row)
        db.flush()
        stats['candidates_created'] += 1
        return row
    if row.status != STATUS_PENDING:
        stats['candidates_skipped_decided'] += 1
        return row
    if row.evidence != evidence or row.score != score or row.mgr_codes != codes:
        row.evidence = evidence
        row.score = score
        row.mgr_codes = codes
        stats['candidates_updated'] += 1
    else:
        stats['candidates_unchanged'] += 1
    return row


def bootstrap(db: Session, *, actor: str = 'bootstrap', dry_run: bool = False) -> Dict[str, Any]:
    """唯一姓名自动确认 + 同名组落 pending 候选（幂等）。

    Returns:
        stats：``unique_linked``（本次新绑定 person 的经理行数）/ ``persons_created`` /
        ``candidates_created`` / ``candidates_updated`` / ``candidates_unchanged`` /
        ``groups_ambiguous``。
    """
    stats: Dict[str, int] = {
        'unique_linked': 0,
        'persons_created': 0,
        'stints_linked': 0,
        'ambiguous_groups': 0,
        'candidates_created': 0,
        'candidates_updated': 0,
        'candidates_unchanged': 0,
        'candidates_skipped_decided': 0,
    }
    managers = db.query(Manager).order_by(Manager.id.asc()).all()
    by_name: Dict[str, List[Manager]] = {}
    for mgr in managers:
        key = (mgr.name or '').strip()
        if key:
            by_name.setdefault(key, []).append(mgr)
    company_names = _company_names(db)
    all_ids = [int(m.id) for m in managers]
    history_funds = _history_funds_by_mgr(db, all_ids)
    windows = _stint_windows(db, all_ids)

    for name, group in by_name.items():
        if len(group) == 1:
            if dry_run:
                continue
            mgr = group[0]
            person = (
                db.query(ManagerPerson).filter(ManagerPerson.id == mgr.person_id).first() if mgr.person_id else None
            )
            if person is None:
                person = ManagerPerson(
                    canonical_name=name,
                    status=STATUS_CONFIRMED,
                    evidence={'source': 'unique_name', 'mgr_codes': [mgr.mgr_code]},
                )
                db.add(person)
                db.flush()
                stats['persons_created'] += 1
                stats['unique_linked'] += 1
                stats['stints_linked'] += _assign_person(db, person, [mgr])
            continue

        stats['ambiguous_groups'] += 1
        evidence = _build_evidence(db, name, group, company_names, history_funds, windows)
        if dry_run:
            continue
        _upsert_candidate(db, name, group, evidence, stats)

    if not dry_run and (stats['unique_linked'] or stats['candidates_created']):
        _add_audit(
            db,
            'bootstrap',
            actor=actor,
            note=f'唯一姓名 {stats["unique_linked"]} 人自动确认；同名组 {stats["ambiguous_groups"]} 组入候选',
            payload=stats,
        )
    return stats


def _candidate_or_raise(db: Session, candidate_id: Optional[int] = None, group_key: Optional[str] = None):
    if candidate_id is not None:
        row = db.query(ManagerIdentityCandidate).filter(ManagerIdentityCandidate.id == candidate_id).first()
    elif group_key:
        row = db.query(ManagerIdentityCandidate).filter(ManagerIdentityCandidate.group_key == group_key).first()
    else:
        row = None
    if row is None:
        raise LookupError('候选组不存在')
    return row


def _managers_for_candidate(db: Session, candidate: ManagerIdentityCandidate) -> List[Manager]:
    codes = [str(c) for c in (candidate.mgr_codes or []) if c]
    if not codes:
        return []
    return db.query(Manager).filter(Manager.mgr_code.in_(codes)).all()


def confirm(
    db: Session,
    *,
    candidate_id: Optional[int] = None,
    group_key: Optional[str] = None,
    actor: str = 'manual',
    note: Optional[str] = None,
) -> Dict[str, Any]:
    """人工确认一组同名候选 = 同一个人：新建/复用 ``manager_persons`` 并绑定。"""
    row = _candidate_or_raise(db, candidate_id, group_key)
    if row.status == STATUS_CONFIRMED:
        return {'candidate_id': row.id, 'status': row.status, 'changed': False}
    if row.status == STATUS_REJECTED:
        raise ValueError('候选组已被否决，不可直接确认（请先复核并记录原因）')
    managers = _managers_for_candidate(db, row)
    if len(managers) < 2:
        raise ValueError('候选组成员少于 2 个，无法确认身份合并')
    existing_ids = {m.person_id for m in managers if m.person_id}
    person: Optional[ManagerPerson] = None
    if len(existing_ids) == 1:
        person = db.query(ManagerPerson).filter(ManagerPerson.id == next(iter(existing_ids))).first()
    if person is None:
        person = ManagerPerson(
            canonical_name=row.name,
            status=STATUS_CONFIRMED,
            evidence=row.evidence,
            note=note,
        )
        db.add(person)
        db.flush()
    linked = _assign_person(db, person, managers)
    row.status = STATUS_CONFIRMED
    row.decided_by = actor
    row.decided_at = now_shanghai()
    if note:
        row.note = note[:500]
    _add_audit(
        db,
        'confirm',
        actor=actor,
        note=note,
        candidate_id=row.id,
        payload={'person_id': person.id, 'mgr_codes': row.mgr_codes, 'evidence': row.evidence},
    )
    return {
        'candidate_id': row.id,
        'status': row.status,
        'person_id': person.id,
        'linked_managers': len(managers),
        'linked_stints': linked,
        'changed': True,
    }


def reject(
    db: Session,
    *,
    candidate_id: Optional[int] = None,
    group_key: Optional[str] = None,
    actor: str = 'manual',
    note: Optional[str] = None,
) -> Dict[str, Any]:
    """人工否决：同名多行**不是**同一个人。若此前被绑过同一 person，一并解绑。"""
    row = _candidate_or_raise(db, candidate_id, group_key)
    if row.status == STATUS_REJECTED:
        return {'candidate_id': row.id, 'status': row.status, 'changed': False}
    managers = _managers_for_candidate(db, row)
    existing_ids = {m.person_id for m in managers if m.person_id}
    unlinked = 0
    if len(existing_ids) == 1 and len(managers) > 1 and all(m.person_id for m in managers):
        for mgr in managers:
            mgr.person_id = None
            unlinked += 1
        stints = db.query(ManagerStint).filter(ManagerStint.mgr_id.in_([int(m.id) for m in managers])).all()
        for stint in stints:
            stint.person_id = None
    row.status = STATUS_REJECTED
    row.decided_by = actor
    row.decided_at = now_shanghai()
    if note:
        row.note = note[:500]
    _add_audit(
        db,
        'reject',
        actor=actor,
        note=note,
        candidate_id=row.id,
        payload={'mgr_codes': row.mgr_codes, 'unlinked_managers': unlinked, 'evidence': row.evidence},
    )
    return {
        'candidate_id': row.id,
        'status': row.status,
        'unlinked_managers': unlinked,
        'changed': True,
    }


def record_conflict(
    db: Session,
    *,
    candidate_id: Optional[int] = None,
    group_key: Optional[str] = None,
    actor: str = 'manual',
    note: Optional[str] = None,
) -> Dict[str, Any]:
    """记录「确有冲突/需复核」（如证据相左、需上游核实）：只留痕，不改裁决状态。"""
    row = _candidate_or_raise(db, candidate_id, group_key)
    _add_audit(
        db,
        'conflict',
        actor=actor,
        note=note,
        candidate_id=row.id,
        payload={'mgr_codes': row.mgr_codes, 'status': row.status, 'evidence': row.evidence},
    )
    return {'candidate_id': row.id, 'status': row.status, 'recorded': True}


def list_candidates(
    db: Session,
    *,
    status: Optional[str] = STATUS_PENDING,
    name: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """只读列出候选组（默认 pending），按评分降序、id 升序。"""
    query = db.query(ManagerIdentityCandidate)
    if status:
        query = query.filter(ManagerIdentityCandidate.status == status)
    if name:
        query = query.filter(ManagerIdentityCandidate.name == name)
    rows = query.order_by(ManagerIdentityCandidate.score.desc(), ManagerIdentityCandidate.id.asc()).all()
    return [
        {
            'id': r.id,
            'group_key': r.group_key,
            'name': r.name,
            'mgr_codes': r.mgr_codes,
            'score': r.score,
            'status': r.status,
            'evidence': r.evidence,
            'decided_by': r.decided_by,
            'decided_at': r.decided_at.isoformat() if r.decided_at else None,
            'note': r.note,
        }
        for r in rows
    ]


__all__ = [
    'STATUS_CONFIRMED',
    'STATUS_PENDING',
    'STATUS_REJECTED',
    'bootstrap',
    'confirm',
    'group_key_for',
    'list_candidates',
    'record_conflict',
    'reject',
    'score_evidence',
]
