from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class LockNoticeRestrictionRule:
    lock_id: str
    brt_block_reason: str
    brt_win_start: str
    brt_win_end: str
    brt_is_blocked: bool

    def serialize_brt_restriction(self) -> Dict[str, Any]:
        return {
            "lock_id": self.lock_id,
            "reason_code": self.brt_block_reason,
            "win_start": self.brt_win_start,
            "win_end": self.brt_win_end,
            "suspended": self.brt_is_blocked,
        }


@dataclass(frozen=True)
class LockNoticeAccessGrant:
    brt_user_id: str
    brt_tenant: str
    brt_role: str
    brt_win_start: str
    brt_win_end: str
    brt_revoked: bool

    def serialize_brt_grant(self) -> Dict[str, Any]:
        return {
            "user_id": self.brt_user_id,
            "tenant": self.brt_tenant,
            "role": self.brt_role,
            "win_start": self.brt_win_start,
            "win_end": self.brt_win_end,
            "revoked": self.brt_revoked,
        }


@dataclass(frozen=True)
class LockNoticeGateDecision:
    lock_id: str
    brt_allowed: bool
    brt_block_reason: str

    def serialize_brt_decision(self) -> Dict[str, Any]:
        return {
            "lock_id": self.lock_id,
            "allowed": self.brt_allowed,
            "reason_code": self.brt_block_reason,
        }


@dataclass(frozen=True)
class LockNoticeVisibilitySnapshot:
    brt_rest_gen: int
    brt_visible_ids: Tuple[str, ...] = field(default_factory=tuple)
    brt_blocked: Tuple[LockNoticeGateDecision, ...] = field(default_factory=tuple)
    brt_all_masked: bool = False
    brt_mask_reason: str = ""

    def serialize_brt_visibility(self) -> Dict[str, Any]:
        return {
            "restriction_generation": self.brt_rest_gen,
            "visible_ids": list(self.brt_visible_ids),
            "blocked": [b.serialize_brt_decision() for b in self.brt_blocked],
            "all_masked": self.brt_all_masked,
            "mask_reason": self.brt_mask_reason,
        }
