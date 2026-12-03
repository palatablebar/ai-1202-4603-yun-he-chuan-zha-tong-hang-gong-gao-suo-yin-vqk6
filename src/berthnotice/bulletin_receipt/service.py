import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, Optional

from berthnotice.canal_parser.contracts import LockNoticeParsedQuery
from berthnotice.draft_restriction.contracts import LockNoticeVisibilitySnapshot
from berthnotice.passage_planner.contracts import LockNoticeRankingPlan
from berthnotice.bulletin_receipt.contracts import LockNoticeEditionVector, LockNoticeReceiptCheck, VoyageReceipt
from berthnotice.bulletin_receipt.voyage_proof import (
    brt_atomic_write_json,
    brt_build_receipt_id,
    brt_compare_editions,
    brt_compute_edition_digest,
)


class LockNoticeStaleReceiptError(RuntimeError):
    def __init__(self, brt_chk: LockNoticeReceiptCheck) -> None:
        super().__init__(brt_chk.brt_block_reason)
        self.brt_check = brt_chk


class LockNoticeAuditService:
    def __init__(self, brt_conn: sqlite3.Connection) -> None:
        self._brt_conn = brt_conn

    def read_brt_editions(self) -> LockNoticeEditionVector:
        brt_rows = self._brt_conn.execute("SELECT brt_domain_slot, brt_generation FROM brt_edition_ledger").fetchall()
        brt_vals = {str(sl): int(gn) for sl, gn in brt_rows}
        return LockNoticeEditionVector(
            brt_lex_g=brt_vals.get("lexicon", 1),
            brt_cat_g=brt_vals.get("catalog", 1),
            brt_res_g=brt_vals.get("restriction", 1),
            brt_tel_g=brt_vals.get("telemetry", 1),
        )

    def issue_brt_receipt(
        self,
        brt_parsed: LockNoticeParsedQuery,
        brt_vis: LockNoticeVisibilitySnapshot,
        brt_plan: LockNoticeRankingPlan,
        brt_cat_gen: int,
        brt_tel_gen: int,
        brt_at: str,
        brt_export: Optional[Path] = None,
    ) -> VoyageReceipt:
        brt_editions = LockNoticeEditionVector(
            brt_lex_g=brt_parsed.brt_lex_gen,
            brt_cat_g=brt_cat_gen,
            brt_res_g=brt_vis.brt_rest_gen,
            brt_tel_g=brt_tel_gen,
        )
        brt_iids = tuple(e.lock_id for e in brt_plan.brt_entries)
        brt_dig = brt_compute_edition_digest(brt_editions, brt_iids, brt_plan.brt_outcome_code)
        brt_rid = brt_build_receipt_id(brt_at, brt_parsed.lockway_query, brt_dig)
        with self._brt_conn:
            self._brt_conn.execute(
                "INSERT OR REPLACE INTO brt_issued_receipts "
                "(brt_receipt_id, brt_issued_at, brt_query_text, brt_outcome_code, brt_editions_json, brt_edition_digest, brt_result_ids_json, brt_feedback_cnt) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, COALESCE((SELECT brt_feedback_cnt FROM brt_issued_receipts WHERE brt_receipt_id = ?), 0))",
                (
                    brt_rid,
                    brt_at,
                    brt_parsed.lockway_query,
                    brt_plan.brt_outcome_code,
                    json.dumps(brt_editions.serialize_brt_editions(), sort_keys=True),
                    brt_dig,
                    json.dumps(list(brt_iids), ensure_ascii=False),
                    brt_rid,
                ),
            )
        brt_slip = VoyageReceipt(
            brt_receipt_id=brt_rid,
            brt_issued_at=brt_at,
            brt_query_text=brt_parsed.lockway_query,
            brt_outcome_code=brt_plan.brt_outcome_code,
            brt_editions=brt_editions,
            brt_edition_digest=brt_dig,
            brt_item_ids=brt_iids,
            brt_feedback_cnt=0,
        )
        if brt_export is not None:
            brt_atomic_write_json(brt_export, brt_slip.serialize_brt_receipt())
        return brt_slip

    def load_brt_receipt(self, brt_receipt_id: str) -> Optional[VoyageReceipt]:
        brt_row = self._brt_conn.execute(
            "SELECT brt_receipt_id, brt_issued_at, brt_query_text, brt_outcome_code, brt_editions_json, brt_edition_digest, brt_result_ids_json, brt_feedback_cnt "
            "FROM brt_issued_receipts WHERE brt_receipt_id = ?",
            (brt_receipt_id,),
        ).fetchone()
        if brt_row is None:
            return None
        brt_ed = json.loads(brt_row[4])
        return VoyageReceipt(
            brt_receipt_id=brt_row[0],
            brt_issued_at=brt_row[1],
            brt_query_text=brt_row[2],
            brt_outcome_code=brt_row[3],
            brt_editions=LockNoticeEditionVector(
                brt_lex_g=int(brt_ed["lexicon"]),
                brt_cat_g=int(brt_ed["catalog"]),
                brt_res_g=int(brt_ed["restriction"]),
                brt_tel_g=int(brt_ed["telemetry"]),
            ),
            brt_edition_digest=brt_row[5],
            brt_item_ids=tuple(json.loads(brt_row[6])),
            brt_feedback_cnt=int(brt_row[7]),
        )

    def verify_brt_receipt(self, brt_receipt_id: str) -> LockNoticeReceiptCheck:
        brt_slip = self.load_brt_receipt(brt_receipt_id)
        if brt_slip is None:
            return LockNoticeReceiptCheck(brt_receipt_id=brt_receipt_id, brt_valid=False, brt_block_reason="LCK_RECEIPT_NOT_FOUND")
        brt_live = self.read_brt_editions()
        return brt_compare_editions(brt_receipt_id, brt_slip.brt_editions, brt_live)

    def submit_brt_feedback(self, brt_receipt_id: str, brt_note: str, brt_at: str) -> Dict[str, Any]:
        brt_chk = self.verify_brt_receipt(brt_receipt_id)
        if not brt_chk.brt_valid:
            raise LockNoticeStaleReceiptError(brt_chk)
        with self._brt_conn:
            self._brt_conn.execute(
                "UPDATE brt_issued_receipts SET brt_feedback_cnt = brt_feedback_cnt + 1 WHERE brt_receipt_id = ?",
                (brt_receipt_id,),
            )
            self._brt_conn.execute(
                "INSERT INTO brt_runtime_state (brt_state_key, brt_state_json, brt_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(brt_state_key) DO UPDATE SET brt_state_json=excluded.brt_state_json, brt_updated_at=excluded.brt_updated_at",
                (f"brt_fb:{brt_receipt_id}", json.dumps({"note": brt_note, "at": brt_at}, ensure_ascii=False), brt_at),
            )
        brt_upd = self.load_brt_receipt(brt_receipt_id)
        return {
            "receipt_id": brt_receipt_id,
            "accepted": True,
            "feedback_count": brt_upd.brt_feedback_cnt if brt_upd else 1,
            "live_editions": brt_chk.brt_live_ed,
        }
