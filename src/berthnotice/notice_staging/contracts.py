from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class LockNoticeCatalogItem:
    lock_id: str
    lockway_title: str
    river_reach: str
    lockway_code: str
    brt_tags: Tuple[str, ...]
    channel_depth_m: float
    brt_base_score: float
    lockway_exp_pos: int
    lockway_is_new: bool
    brt_win_start: str
    brt_win_end: str
    brt_meta: Dict[str, Any] = field(default_factory=dict)

    def serialize_brt_item(self) -> Dict[str, Any]:
        return {
            "lock_id": self.lock_id,
            "title": self.lockway_title,
            "river_reach": self.river_reach,
            "spec_code": self.lockway_code,
            "tags": list(self.brt_tags),
            "channel_depth_m": self.channel_depth_m,
            "brt_base_score": self.brt_base_score,
            "exposure_pos": self.lockway_exp_pos,
            "is_new": self.lockway_is_new,
            "window_start": self.brt_win_start,
            "window_end": self.brt_win_end,
            "extra_meta": dict(self.brt_meta),
        }


@dataclass(frozen=True)
class LockNoticeRejectedRow:
    brt_row_idx: int
    brt_cand_id: str
    brt_block_reason: str
    brt_detail: str

    def serialize_brt_rejected(self) -> Dict[str, Any]:
        return {
            "row_index": self.brt_row_idx,
            "candidate_id": self.brt_cand_id,
            "reason_code": self.brt_block_reason,
            "detail": self.brt_detail,
        }


@dataclass(frozen=True)
class LockNoticeStageSummary:
    brt_batch_id: str
    brt_accepted_n: int
    brt_rejected_rows: Tuple[LockNoticeRejectedRow, ...]

    def serialize_brt_stage(self) -> Dict[str, Any]:
        return {
            "batch_id": self.brt_batch_id,
            "accepted_count": self.brt_accepted_n,
            "rejected": [r.serialize_brt_rejected() for r in self.brt_rejected_rows],
        }


@dataclass(frozen=True)
class LockNoticeEditionRecord:
    brt_generation: int
    brt_item_n: int
    brt_source_action: str
    brt_pub_at: str

    def serialize_brt_edition(self) -> Dict[str, Any]:
        return {
            "generation": self.brt_generation,
            "item_count": self.brt_item_n,
            "source_action": self.brt_source_action,
            "published_at": self.brt_pub_at,
        }
