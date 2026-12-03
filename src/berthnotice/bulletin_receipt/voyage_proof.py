import hashlib
import json
import os
from pathlib import Path
from typing import Dict, List, Sequence

from berthnotice.bulletin_receipt.contracts import LockNoticeEditionVector, LockNoticeReceiptCheck


def brt_compute_edition_digest(brt_editions: LockNoticeEditionVector, brt_iids: Sequence[str], brt_outc: str) -> str:
    brt_body = json.dumps(
        {"editions": brt_editions.serialize_brt_editions(), "items": list(brt_iids), "outcome": brt_outc, "pkg": "berthnotice"},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(brt_body.encode("utf-8")).hexdigest()[:24]


def brt_build_receipt_id(brt_at: str, lockway_query: str, brt_dig: str) -> str:
    brt_seed = f"{brt_at}|{lockway_query}|{brt_dig}|VOY"
    return "VOY-" + hashlib.sha256(brt_seed.encode("utf-8")).hexdigest()[:12].upper()


def brt_compare_editions(
    brt_receipt_id: str,
    brt_bound: LockNoticeEditionVector,
    brt_live: LockNoticeEditionVector,
) -> LockNoticeReceiptCheck:
    brt_bm = brt_bound.serialize_brt_editions()
    brt_lm = brt_live.serialize_brt_editions()
    brt_diffs: List[str] = [sl for sl in ("lexicon", "catalog", "restriction", "telemetry") if brt_bm[sl] != brt_lm[sl]]
    if brt_diffs:
        return LockNoticeReceiptCheck(
            brt_receipt_id=brt_receipt_id,
            brt_valid=False,
            brt_block_reason="LCK_STALE_EDITION_MISMATCH",
            brt_mismatched=tuple(brt_diffs),
            brt_bound_ed=brt_bm,
            brt_live_ed=brt_lm,
        )
    return LockNoticeReceiptCheck(
        brt_receipt_id=brt_receipt_id,
        brt_valid=True,
        brt_block_reason="LCK_RECEIPT_VALID",
        brt_mismatched=(),
        brt_bound_ed=brt_bm,
        brt_live_ed=brt_lm,
    )


def brt_atomic_write_json(brt_dst: Path, brt_payload: Dict[str, object]) -> Path:
    brt_dst.parent.mkdir(parents=True, exist_ok=True)
    brt_tmp = brt_dst.with_suffix(brt_dst.suffix + ".tmp")
    brt_tmp.write_text(json.dumps(brt_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(brt_tmp, brt_dst)
    return brt_dst
