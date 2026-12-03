from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class LockNoticeRecallHit:
    lock_id: str
    brt_bm25: float
    brt_sec_raw: float
    brt_rrf: float
    brt_ips: float
    brt_matched: Tuple[str, ...]
    brt_ch_note: str
    brt_tier: int = 0

    def serialize_brt_hit(self) -> Dict[str, Any]:
        return {
            "lock_id": self.lock_id,
            "bm25_raw": round(self.brt_bm25, 6),
            "secondary_raw": round(self.brt_sec_raw, 6),
            "rrf_score": round(self.brt_rrf, 6),
            "ips_weight": round(self.brt_ips, 6),
            "matched_terms": list(self.brt_matched),
            "channel_note": self.brt_ch_note,
            "relaxation_tier": self.brt_tier,
        }


@dataclass(frozen=True)
class LockNoticeRecallResult:
    brt_status: str
    brt_tier_used: int
    brt_trace: Tuple[str, ...] = field(default_factory=tuple)
    brt_hits: Tuple[LockNoticeRecallHit, ...] = field(default_factory=tuple)

    def serialize_brt_recall(self) -> Dict[str, Any]:
        return {
            "status_code": self.brt_status,
            "relaxation_tier": self.brt_tier_used,
            "relaxation_trace": list(self.brt_trace),
            "hits": [h.serialize_brt_hit() for h in self.brt_hits],
        }
