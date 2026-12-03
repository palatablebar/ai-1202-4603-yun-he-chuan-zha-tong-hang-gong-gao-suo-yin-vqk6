from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class LockNoticeRankedEntry:
    lock_id: str
    lockway_title: str
    river_reach: str
    brt_score: float
    brt_prob: float
    brt_sig_val: float
    brt_sig_src: str
    brt_fb_reason: str
    brt_dec_reason: str
    brt_ood: bool = False
    brt_exp_arm: str = ""
    brt_quote: str = ""
    brt_qstart: int = -1
    brt_qend: int = -1
    brt_members: Tuple[str, ...] = field(default_factory=tuple)

    def serialize_brt_entry(self) -> Dict[str, Any]:
        brt_out: Dict[str, Any] = {
            "lock_id": self.lock_id,
            "title": self.lockway_title,
            "river_reach": self.river_reach,
            "final_score": round(self.brt_score, 6),
            "calibrated_prob": round(self.brt_prob, 6),
            "signal": {
                "value": round(self.brt_sig_val, 6),
                "unit": "m",
                "source": self.brt_sig_src,
                "fallback_reason": self.brt_fb_reason,
            },
            "decision_reason": self.brt_dec_reason,
            "ood_rejected": self.brt_ood,
        }
        if self.brt_exp_arm:
            brt_out["assigned_arm"] = self.brt_exp_arm
        if self.brt_quote:
            brt_out["citation"] = {
                "quote": self.brt_quote,
                "start": self.brt_qstart,
                "end": self.brt_qend,
            }
        if self.brt_members:
            brt_out["cluster_members"] = list(self.brt_members)
        return brt_out


@dataclass(frozen=True)
class LockNoticeRankingPlan:
    brt_outcome_code: str
    brt_entries: Tuple[LockNoticeRankedEntry, ...] = field(default_factory=tuple)
    brt_quotas: Dict[str, int] = field(default_factory=dict)
    brt_exp_arm: str = ""
    brt_tripped: bool = False
    brt_trip_msg: str = ""
    brt_answer: str = ""

    def serialize_brt_plan(self) -> Dict[str, Any]:
        return {
            "outcome_code": self.brt_outcome_code,
            "open_locks": [e.serialize_brt_entry() for e in self.brt_entries],
            "quota_allocation": dict(self.brt_quotas),
            "experiment_arm": self.brt_exp_arm,
            "breaker_tripped": self.brt_tripped,
            "breaker_reason": self.brt_trip_msg,
            "grounded_answer": self.brt_answer,
        }
