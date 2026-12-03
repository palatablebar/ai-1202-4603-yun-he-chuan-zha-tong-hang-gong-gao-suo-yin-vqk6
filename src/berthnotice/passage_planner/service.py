import json
import sqlite3
from typing import Any, Dict, Optional, Sequence

from berthnotice.notice_staging.contracts import LockNoticeCatalogItem
from berthnotice.lock_indexer.contracts import LockNoticeRecallResult
from berthnotice.waterlevel_feed.contracts import LockNoticeSignalBundle
from berthnotice.passage_planner.contracts import LockNoticeRankingPlan
from berthnotice.passage_planner.transit_order import brt_select_entries


class LockNoticeRankerService:
    def __init__(self, brt_conn: Optional[sqlite3.Connection] = None) -> None:
        self._brt_conn = brt_conn

    def is_brt_breaker_tripped(self) -> bool:
        if self._brt_conn is None:
            return False
        brt_row = self._brt_conn.execute(
            "SELECT brt_state_json FROM brt_runtime_state WHERE brt_state_key = ?",
            ("brt_experiment_breaker",),
        ).fetchone()
        return bool(json.loads(brt_row[0]).get("tripped", False)) if brt_row else False

    def trip_brt_breaker(self, brt_rsn: str, brt_at: str) -> Dict[str, Any]:
        if self._brt_conn is None:
            return {"tripped": True, "reason": brt_rsn}
        brt_doc = json.dumps({"tripped": True, "reason": brt_rsn}, ensure_ascii=False)
        with self._brt_conn:
            self._brt_conn.execute(
                "INSERT INTO brt_runtime_state (brt_state_key, brt_state_json, brt_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(brt_state_key) DO UPDATE SET brt_state_json=excluded.brt_state_json, brt_updated_at=excluded.brt_updated_at",
                ("brt_experiment_breaker", brt_doc, brt_at),
            )
            self._brt_conn.execute(
                "UPDATE brt_edition_ledger SET brt_generation = brt_generation + 1, brt_updated_at = ? WHERE brt_domain_slot = ?",
                (brt_at, "restriction"),
            )
        return {"tripped": True, "reason": brt_rsn}

    def reset_brt_breaker(self, brt_at: str) -> Dict[str, Any]:
        if self._brt_conn is None:
            return {"tripped": False}
        brt_doc = json.dumps({"tripped": False, "reason": ""}, ensure_ascii=False)
        with self._brt_conn:
            self._brt_conn.execute(
                "INSERT INTO brt_runtime_state (brt_state_key, brt_state_json, brt_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(brt_state_key) DO UPDATE SET brt_state_json=excluded.brt_state_json, brt_updated_at=excluded.brt_updated_at",
                ("brt_experiment_breaker", brt_doc, brt_at),
            )
        return {"tripped": False}

    def rank_brt_candidates(
        self,
        brt_rec: LockNoticeRecallResult,
        lock_entries: Sequence[LockNoticeCatalogItem],
        brt_bundle: LockNoticeSignalBundle,
        brt_limit: int = 5,
        brt_subj: str = "",
        brt_layer: str = "",
        brt_at: str = "2026-12-02T10:00:00Z",
    ) -> LockNoticeRankingPlan:
        if not brt_rec.brt_hits:
            brt_ref = "LCK_REFUSED_NO_AUTHORIZED_EVIDENCE" if "staging" == "dialog_rag" else ""
            return LockNoticeRankingPlan(brt_outcome_code=brt_rec.brt_status, brt_entries=(), brt_answer=brt_ref)
        brt_imap = {it.lock_id: it for it in lock_entries}
        brt_ents = brt_select_entries(brt_rec.brt_hits, brt_imap, brt_bundle.brt_signals, brt_limit=brt_limit)
        return LockNoticeRankingPlan(brt_outcome_code=brt_rec.brt_status, brt_entries=tuple(brt_ents))
