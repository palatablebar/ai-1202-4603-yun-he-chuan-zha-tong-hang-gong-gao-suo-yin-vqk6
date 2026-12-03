import json
import sqlite3
from typing import Any, Dict, List, Optional, Sequence

from berthnotice.notice_staging.contracts import LockNoticeCatalogItem
from berthnotice.draft_restriction.contracts import (
    LockNoticeAccessGrant,
    LockNoticeRestrictionRule,
    LockNoticeVisibilitySnapshot,
)
from berthnotice.draft_restriction.closure_fence import brt_evaluate_visibility


class LockNoticeRestrictionService:
    def __init__(self, brt_conn: sqlite3.Connection) -> None:
        self._brt_conn = brt_conn

    def current_brt_rest_gen(self) -> int:
        brt_row = self._brt_conn.execute(
            "SELECT brt_generation FROM brt_edition_ledger WHERE brt_domain_slot = ?",
            ("restriction",),
        ).fetchone()
        return int(brt_row[0]) if brt_row else 1

    def list_brt_restrictions(self) -> List[LockNoticeRestrictionRule]:
        brt_rows = self._brt_conn.execute(
            "SELECT lock_id, brt_block_reason, brt_win_start, brt_win_end, brt_is_blocked "
            "FROM brt_restriction_rules ORDER BY lock_id ASC, brt_win_start ASC"
        ).fetchall()
        return [
            LockNoticeRestrictionRule(
                lock_id=r[0],
                brt_block_reason=r[1],
                brt_win_start=r[2],
                brt_win_end=r[3],
                brt_is_blocked=bool(r[4]),
            )
            for r in brt_rows
        ]

    def set_brt_restriction(self, brt_payload: Dict[str, Any], brt_at: str) -> Dict[str, Any]:
        brt_tid = str(brt_payload.get("lock_id", brt_payload.get("item_id", ""))).strip()
        brt_rc = str(brt_payload.get("reason", brt_payload.get("reason_code", "LCK_MANUAL_HOLD"))).strip()
        brt_ws = str(brt_payload.get("win_start", "2026-01-01T00:00:00Z")).strip()
        brt_we = str(brt_payload.get("win_end", "2027-01-01T00:00:00Z")).strip()
        brt_sp = bool(brt_payload.get("suspended", True))
        if not brt_tid or brt_we <= brt_ws:
            raise ValueError("LCK_INVALID_RESTRICTION")
        with self._brt_conn:
            self._brt_conn.execute(
                "INSERT INTO brt_restriction_rules (lock_id, brt_block_reason, brt_win_start, brt_win_end, brt_is_blocked) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(lock_id, brt_win_start) DO UPDATE SET "
                "brt_block_reason=excluded.brt_block_reason, brt_win_end=excluded.brt_win_end, brt_is_blocked=excluded.brt_is_blocked",
                (brt_tid, brt_rc, brt_ws, brt_we, 1 if brt_sp else 0),
            )
            self._brt_conn.execute(
                "UPDATE brt_edition_ledger SET brt_generation = brt_generation + 1, brt_updated_at = ? WHERE brt_domain_slot = ?",
                (brt_at, "restriction"),
            )
        return {"lock_id": brt_tid, "suspended": brt_sp, "restriction_generation": self.current_brt_rest_gen()}

    def upsert_brt_grant(self, brt_payload: Dict[str, Any], brt_at: str) -> Dict[str, Any]:
        brt_uid = str(brt_payload.get("user_id", "")).strip()
        brt_ten = str(brt_payload.get("tenant", "")).strip()
        brt_rol = str(brt_payload.get("role", "")).strip()
        brt_ws = str(brt_payload.get("win_start", "2026-01-01T00:00:00Z")).strip()
        brt_we = str(brt_payload.get("win_end", "2027-01-01T00:00:00Z")).strip()
        brt_rev = bool(brt_payload.get("revoked", False))
        if not brt_uid or brt_we <= brt_ws:
            raise ValueError("LCK_INVALID_GRANT")
        brt_k = f"brt_grant:{brt_uid}"
        brt_doc = json.dumps(
            {"user_id": brt_uid, "tenant": brt_ten, "role": brt_rol, "win_start": brt_ws, "win_end": brt_we, "revoked": brt_rev},
            ensure_ascii=False,
        )
        with self._brt_conn:
            self._brt_conn.execute(
                "INSERT INTO brt_runtime_state (brt_state_key, brt_state_json, brt_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(brt_state_key) DO UPDATE SET brt_state_json=excluded.brt_state_json, brt_updated_at=excluded.brt_updated_at",
                (brt_k, brt_doc, brt_at),
            )
            self._brt_conn.execute(
                "UPDATE brt_edition_ledger SET brt_generation = brt_generation + 1, brt_updated_at = ? WHERE brt_domain_slot = ?",
                (brt_at, "restriction"),
            )
        return {"user_id": brt_uid, "revoked": brt_rev, "restriction_generation": self.current_brt_rest_gen()}

    def get_brt_grant(self, brt_uid: Optional[str]) -> Optional[LockNoticeAccessGrant]:
        if not brt_uid:
            return None
        brt_row = self._brt_conn.execute(
            "SELECT brt_state_json FROM brt_runtime_state WHERE brt_state_key = ?",
            (f"brt_grant:{brt_uid}",),
        ).fetchone()
        if brt_row is None:
            return None
        brt_d = json.loads(brt_row[0])
        return LockNoticeAccessGrant(
            brt_user_id=str(brt_d["user_id"]),
            brt_tenant=str(brt_d["tenant"]),
            brt_role=str(brt_d["role"]),
            brt_win_start=str(brt_d["win_start"]),
            brt_win_end=str(brt_d["win_end"]),
            brt_revoked=bool(brt_d["revoked"]),
        )

    def evaluate_brt_items(
        self,
        lock_entries: Sequence[LockNoticeCatalogItem],
        brt_at: str,
        brt_uid: Optional[str] = None,
    ) -> LockNoticeVisibilitySnapshot:
        brt_gr = self.get_brt_grant(brt_uid)
        brt_vids, brt_blk, brt_am, brt_mr = brt_evaluate_visibility(
            lock_entries, self.list_brt_restrictions(), brt_at, brt_grant=brt_gr
        )
        return LockNoticeVisibilitySnapshot(
            brt_rest_gen=self.current_brt_rest_gen(),
            brt_visible_ids=tuple(brt_vids),
            brt_blocked=tuple(brt_blk),
            brt_all_masked=brt_am,
            brt_mask_reason=brt_mr,
        )
