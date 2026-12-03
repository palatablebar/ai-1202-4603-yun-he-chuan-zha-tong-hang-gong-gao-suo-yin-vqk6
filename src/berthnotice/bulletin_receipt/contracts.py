from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class LockNoticeEditionVector:
    brt_lex_g: int
    brt_cat_g: int
    brt_res_g: int
    brt_tel_g: int

    def serialize_brt_editions(self) -> Dict[str, int]:
        return {
            "lexicon": self.brt_lex_g,
            "catalog": self.brt_cat_g,
            "restriction": self.brt_res_g,
            "telemetry": self.brt_tel_g,
        }


@dataclass(frozen=True)
class VoyageReceipt:
    brt_receipt_id: str
    brt_issued_at: str
    brt_query_text: str
    brt_outcome_code: str
    brt_editions: LockNoticeEditionVector
    brt_edition_digest: str
    brt_item_ids: Tuple[str, ...] = field(default_factory=tuple)
    brt_feedback_cnt: int = 0

    def serialize_brt_receipt(self) -> Dict[str, Any]:
        return {
            "receipt_id": self.brt_receipt_id,
            "issued_at": self.brt_issued_at,
            "query_text": self.brt_query_text,
            "outcome_code": self.brt_outcome_code,
            "editions": self.brt_editions.serialize_brt_editions(),
            "edition_digest": self.brt_edition_digest,
            "item_ids": list(self.brt_item_ids),
            "feedback_count": self.brt_feedback_cnt,
        }


@dataclass(frozen=True)
class LockNoticeReceiptCheck:
    brt_receipt_id: str
    brt_valid: bool
    brt_block_reason: str
    brt_mismatched: Tuple[str, ...] = field(default_factory=tuple)
    brt_bound_ed: Dict[str, int] = field(default_factory=dict)
    brt_live_ed: Dict[str, int] = field(default_factory=dict)

    def serialize_brt_check(self) -> Dict[str, Any]:
        return {
            "receipt_id": self.brt_receipt_id,
            "valid": self.brt_valid,
            "reason_code": self.brt_block_reason,
            "mismatched_slots": list(self.brt_mismatched),
            "bound_editions": dict(self.brt_bound_ed),
            "live_editions": dict(self.brt_live_ed),
        }
