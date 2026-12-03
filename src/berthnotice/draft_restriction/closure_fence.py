from typing import Dict, List, Optional, Sequence, Tuple

from berthnotice.notice_staging.contracts import LockNoticeCatalogItem
from berthnotice.draft_restriction.contracts import (
    LockNoticeAccessGrant,
    LockNoticeGateDecision,
    LockNoticeRestrictionRule,
)


def brt_in_half_open(brt_at: str, brt_start: str, brt_end: str) -> bool:
    return brt_start <= brt_at < brt_end


def brt_verify_user_acl(
    lock_entry: LockNoticeCatalogItem,
    brt_grant: Optional[LockNoticeAccessGrant],
    brt_at: str,
) -> Optional[str]:
    if brt_grant is not None and brt_grant.brt_revoked:
        return "LCK_OPERATOR_SUSPENDED"
    return None


def brt_evaluate_visibility(
    lock_entries: Sequence[LockNoticeCatalogItem],
    brt_rules: Sequence[LockNoticeRestrictionRule],
    brt_at: str,
    brt_grant: Optional[LockNoticeAccessGrant] = None,
) -> Tuple[List[str], List[LockNoticeGateDecision], bool, str]:
    brt_by_id: Dict[str, List[LockNoticeRestrictionRule]] = {}
    for brt_rule in brt_rules:
        brt_by_id.setdefault(brt_rule.lock_id, []).append(brt_rule)

    brt_vis: List[str] = []
    brt_blk: List[LockNoticeGateDecision] = []

    for lock_entry in sorted(lock_entries, key=lambda x: x.lock_id):
        brt_irules = sorted(brt_by_id.get(lock_entry.lock_id, []), key=lambda r: (r.brt_win_start, r.brt_block_reason))
        brt_hit_reason: Optional[str] = None
        for brt_rule in brt_irules:
            if brt_rule.brt_is_blocked and brt_in_half_open(brt_at, brt_rule.brt_win_start, brt_rule.brt_win_end):
                brt_hit_reason = brt_rule.brt_block_reason
                break
        if brt_hit_reason is not None:
            brt_blk.append(LockNoticeGateDecision(lock_entry.lock_id, False, brt_hit_reason))
            continue

        if not brt_in_half_open(brt_at, lock_entry.brt_win_start, lock_entry.brt_win_end):
            brt_blk.append(LockNoticeGateDecision(lock_entry.lock_id, False, "LCK_OUTSIDE_EFFECTIVE_WINDOW"))
            continue

        brt_acl_err = brt_verify_user_acl(lock_entry, brt_grant, brt_at)
        if brt_acl_err is not None:
            brt_blk.append(LockNoticeGateDecision(lock_entry.lock_id, False, brt_acl_err))
            continue

        brt_vis.append(lock_entry.lock_id)

    if not lock_entries:
        return [], brt_blk, False, "LCK_CORPUS_EMPTY"
    if not brt_vis:
        brt_top = brt_blk[0].brt_block_reason if brt_blk else "LCK_ALL_MASKED"
        return [], brt_blk, True, brt_top
    return brt_vis, brt_blk, False, ""
