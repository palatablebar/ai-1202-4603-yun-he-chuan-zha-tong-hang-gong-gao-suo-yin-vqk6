import json
import sqlite3
from typing import Any, Dict, List, Optional, Sequence

from berthnotice.notice_staging.contracts import (
    LockNoticeAnnouncement,
    LockNoticeCatalogItem,
    LockNoticeEditionRecord,
    LockNoticeRetractionSummary,
    LockNoticeStageSummary,
)
from berthnotice.notice_staging.delta_commit import (
    brt_deserialize_catalog,
    brt_serialize_catalog,
    brt_validate_stage_rows,
)
from berthnotice.notice_staging.retraction import (
    brt_apply_retraction,
    brt_collect_invalid_terms,
    brt_collect_retracted_query_terms,
    brt_filter_live_present_terms,
    brt_is_row_suppressed_by,
    brt_reapply_retractions,
)


class LockNoticeCatalogConflictError(RuntimeError):
    pass


class LockNoticeAnnouncementError(ValueError):
    pass


class LockNoticeCatalogService:
    def __init__(self, brt_conn: sqlite3.Connection) -> None:
        self._brt_conn = brt_conn

    def current_brt_cat_gen(self) -> int:
        brt_row = self._brt_conn.execute(
            "SELECT brt_generation FROM brt_edition_ledger WHERE brt_domain_slot = ?",
            ("catalog",),
        ).fetchone()
        return int(brt_row[0]) if brt_row else 1

    def list_brt_items(self) -> List[LockNoticeCatalogItem]:
        brt_rows = self._brt_conn.execute(
            "SELECT lock_id, lockway_title, river_reach, lockway_code, lockway_tags_json, channel_depth_m, "
            "brt_base_score, lockway_exp_pos, lockway_is_new, brt_win_start, brt_win_end, lockway_meta_json "
            "FROM brt_active_lockways ORDER BY lock_id ASC"
        ).fetchall()
        return [
            LockNoticeCatalogItem(
                lock_id=r[0],
                lockway_title=r[1],
                river_reach=r[2],
                lockway_code=r[3],
                brt_tags=tuple(json.loads(r[4])),
                channel_depth_m=float(r[5]),
                brt_base_score=float(r[6]),
                lockway_exp_pos=int(r[7]),
                lockway_is_new=bool(r[8]),
                brt_win_start=r[9],
                brt_win_end=r[10],
                brt_meta=json.loads(r[11]),
            )
            for r in brt_rows
        ]

    def stage_brt_batch(self, brt_batch_id: str, brt_rows: Sequence[Dict[str, Any]], brt_at: str) -> LockNoticeStageSummary:
        brt_bid = brt_batch_id.strip()
        if not brt_bid:
            raise ValueError("LCK_EMPTY_BATCH_ID")
        brt_ok, brt_bad = brt_validate_stage_rows(brt_rows)
        with self._brt_conn:
            self._brt_conn.execute("DELETE FROM brt_staged_lockways WHERE brt_batch_id = ?", (brt_bid,))
            for lock_entry in brt_ok:
                self._brt_conn.execute(
                    "INSERT INTO brt_staged_lockways (brt_batch_id, lock_id, brt_snapshot_json, brt_updated_at) "
                    "VALUES (?, ?, ?, ?)",
                    (brt_bid, lock_entry.lock_id, json.dumps(lock_entry.serialize_brt_item(), ensure_ascii=False), brt_at),
                )
        return LockNoticeStageSummary(brt_batch_id=brt_bid, brt_accepted_n=len(brt_ok), brt_rejected_rows=tuple(brt_bad))

    # ---- 夜航加开公告登记 --------------------------------------------------

    def upsert_brt_announcement(self, brt_payload: Dict[str, Any], brt_at: str) -> LockNoticeAnnouncement:
        brt_aid = str(brt_payload.get("announcement_id", "")).strip()
        brt_bid = str(brt_payload.get("batch_id", "")).strip()
        brt_ws = str(brt_payload.get("night_win_start", "")).strip()
        brt_we = str(brt_payload.get("night_win_end", "")).strip()
        if not brt_aid or not brt_bid or not brt_ws or not brt_we:
            raise LockNoticeAnnouncementError("LCK_INVALID_ANNOUNCEMENT")
        if brt_we <= brt_ws:
            raise LockNoticeAnnouncementError("LCK_INVALID_NIGHT_WINDOW")
        brt_status = str(brt_payload.get("status", "open")).strip() or "open"
        brt_terms_raw = brt_payload.get("night_terms", [])
        if isinstance(brt_terms_raw, str):
            brt_terms_raw = [brt_terms_raw]
        brt_terms = tuple(str(t).strip() for t in brt_terms_raw if str(t).strip())
        if self._brt_conn.execute(
            "SELECT 1 FROM brt_retraction_ledger WHERE brt_announcement_id = ?", (brt_aid,)
        ).fetchone():
            raise LockNoticeAnnouncementError(f"LCK_ANNOUNCEMENT_ALREADY_RETRACTED: {brt_aid}")
        brt_existing = self._brt_conn.execute(
            "SELECT brt_created_at, brt_meta_json FROM brt_notice_announcements WHERE brt_announcement_id = ?",
            (brt_aid,),
        ).fetchone()
        brt_created = brt_existing[0] if brt_existing else brt_at
        brt_meta = dict(brt_payload.get("extra_meta", {})) if isinstance(brt_payload.get("extra_meta"), dict) else {}
        brt_std = {
            "announcement_id", "batch_id", "status", "night_win_start", "night_win_end",
            "night_terms", "extra_meta", "at",
        }
        for brt_k, brt_v in brt_payload.items():
            if brt_k not in brt_std:
                brt_meta[brt_k] = brt_v
        with self._brt_conn:
            self._brt_conn.execute(
                "INSERT OR REPLACE INTO brt_notice_announcements "
                "(brt_announcement_id, brt_batch_id, brt_status, brt_night_win_start, brt_night_win_end, "
                "brt_night_terms_json, brt_created_at, brt_updated_at, brt_meta_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    brt_aid,
                    brt_bid,
                    brt_status,
                    brt_ws,
                    brt_we,
                    json.dumps(list(brt_terms), ensure_ascii=False),
                    brt_created,
                    brt_at,
                    json.dumps(brt_meta, ensure_ascii=False),
                ),
            )
        return LockNoticeAnnouncement(
            brt_announcement_id=brt_aid,
            brt_batch_id=brt_bid,
            brt_status=brt_status,
            brt_night_win_start=brt_ws,
            brt_night_win_end=brt_we,
            brt_night_terms=brt_terms,
            brt_created_at=brt_created,
            brt_updated_at=brt_at,
        )

    def list_brt_announcements(self) -> List[LockNoticeAnnouncement]:
        brt_rows = self._brt_conn.execute(
            "SELECT brt_announcement_id, brt_batch_id, brt_status, brt_night_win_start, brt_night_win_end, "
            "brt_night_terms_json, brt_created_at, brt_updated_at FROM brt_notice_announcements "
            "ORDER BY brt_created_at ASC, brt_announcement_id ASC"
        ).fetchall()
        return [
            LockNoticeAnnouncement(
                brt_announcement_id=r[0],
                brt_batch_id=r[1],
                brt_status=r[2],
                brt_night_win_start=r[3],
                brt_night_win_end=r[4],
                brt_night_terms=tuple(json.loads(r[5])),
                brt_created_at=r[6],
                brt_updated_at=r[7],
            )
            for r in brt_rows
        ]

    def list_brt_retracted_announcements(self) -> List[LockNoticeAnnouncement]:
        brt_retracted_ids = {
            str(r[0]) for r in self._brt_conn.execute("SELECT brt_announcement_id FROM brt_retraction_ledger").fetchall()
        }
        return [a for a in self.list_brt_announcements() if a.brt_announcement_id in brt_retracted_ids]

    def get_brt_announcement(self, brt_announcement_id: str) -> Optional[LockNoticeAnnouncement]:
        for brt_announcement in self.list_brt_announcements():
            if brt_announcement.brt_announcement_id == brt_announcement_id:
                return brt_announcement
        return None

    def is_brt_announcement_retracted(self, brt_announcement_id: str) -> bool:
        return bool(
            self._brt_conn.execute(
                "SELECT 1 FROM brt_retraction_ledger WHERE brt_announcement_id = ?", (brt_announcement_id,)
            ).fetchone()
        )

    def list_brt_suppressed_terms(self, brt_live_items: Optional[Sequence[LockNoticeCatalogItem]] = None) -> List[str]:
        """撤回即失效且当前在线目录已不再承载的闸名/标签，供召回打分前剔除。"""
        brt_retracted = self.list_brt_retracted_announcements()
        if not brt_retracted:
            return []
        brt_candidates = brt_collect_retracted_query_terms(brt_retracted)
        brt_live = list(brt_live_items) if brt_live_items is not None else self.list_brt_items()
        return brt_filter_live_present_terms(brt_candidates, brt_live)

    def _brt_reapply_retractions_in_db(self) -> None:
        brt_items = self.list_brt_items()
        brt_retracted = self.list_brt_retracted_announcements()
        brt_clean = brt_reapply_retractions(brt_items, brt_retracted)
        brt_clean_ids = {it.lock_id for it in brt_clean}
        with self._brt_conn:
            for brt_item in brt_items:
                if brt_item.lock_id not in brt_clean_ids:
                    self._brt_conn.execute("DELETE FROM brt_active_lockways WHERE lock_id = ?", (brt_item.lock_id,))
            for brt_item in brt_clean:
                self._upsert_brt_row(brt_item)

    def _brt_stage_has_retracted_row(self, brt_batch_id: str) -> bool:
        brt_retracted = self.list_brt_retracted_announcements()
        if not brt_retracted:
            return False
        brt_rows = self._brt_conn.execute(
            "SELECT brt_snapshot_json FROM brt_staged_lockways WHERE brt_batch_id = ? ORDER BY lock_id ASC",
            (brt_batch_id,),
        ).fetchall()
        for (brt_blob,) in brt_rows:
            brt_item = brt_deserialize_catalog("[" + brt_blob + "]")[0]
            brt_hit, _ann = brt_is_row_suppressed_by(brt_item, brt_retracted)
            if brt_hit:
                return True
        return False

    def retract_brt_announcement(
        self,
        brt_announcement_id: str,
        brt_at: str,
        brt_idempotency_key: str = "",
    ) -> LockNoticeRetractionSummary:
        """撤回夜航加开公告：失效其自身行、留存仍可用更正并递增目录世代（幂等）。"""
        brt_aid = brt_announcement_id.strip()
        if not brt_aid:
            raise LockNoticeAnnouncementError("LCK_EMPTY_ANNOUNCEMENT_ID")
        brt_key = brt_idempotency_key.strip() or brt_aid
        brt_prev = self._brt_conn.execute(
            "SELECT brt_outcome_json, brt_catalog_generation, brt_retracted_at FROM brt_retraction_ledger "
            "WHERE brt_announcement_id = ?",
            (brt_aid,),
        ).fetchone()
        brt_gen = self.current_brt_cat_gen()
        if brt_prev is not None:
            brt_stored = json.loads(brt_prev[0])
            return LockNoticeRetractionSummary(
                brt_announcement_id=brt_aid,
                brt_applied=False,
                brt_already_retracted=True,
                brt_removed_row_n=int(brt_stored.get("removed_row_count", 0)),
                brt_retained_correction_n=int(brt_stored.get("retained_correction_count", 0)),
                brt_suppressed_terms=tuple(brt_stored.get("suppressed_terms", [])),
                brt_catalog_generation=int(brt_prev[1]),
                brt_retracted_at=str(brt_prev[2]),
            )
        brt_announcement = self.get_brt_announcement(brt_aid)
        if brt_announcement is None:
            brt_announcement = LockNoticeAnnouncement(
                brt_announcement_id=brt_aid,
                brt_batch_id="",
                brt_status="retracted",
                brt_night_win_start="",
                brt_night_win_end="",
                brt_night_terms=(),
                brt_created_at=brt_at,
                brt_updated_at=brt_at,
            )
        brt_items = self.list_brt_items()
        brt_invalid = brt_collect_invalid_terms(brt_announcement, brt_items)
        brt_kept, brt_removed, brt_retained = brt_apply_retraction(brt_items, brt_announcement, brt_invalid)
        brt_kept_ids = {it.lock_id for it in brt_kept}
        with self._brt_conn:
            if self._brt_conn.execute(
                "SELECT 1 FROM brt_catalog_snapshots WHERE brt_generation = ?", (brt_gen,)
            ).fetchone() is None:
                self._save_brt_snapshot(brt_gen, "baseline", brt_at)
            for brt_item in brt_items:
                if brt_item.lock_id not in brt_kept_ids:
                    self._brt_conn.execute("DELETE FROM brt_active_lockways WHERE lock_id = ?", (brt_item.lock_id,))
            for brt_item in brt_kept:
                self._upsert_brt_row(brt_item)
            brt_next = brt_gen + 1
            brt_outcome = {
                "removed_row_count": brt_removed,
                "retained_correction_count": brt_retained,
                "suppressed_terms": list(brt_invalid),
            }
            self._brt_conn.execute(
                "INSERT INTO brt_retraction_ledger "
                "(brt_announcement_id, brt_retracted_at, brt_catalog_generation, brt_outcome_json) VALUES (?, ?, ?, ?)",
                (brt_aid, brt_at, brt_next, json.dumps(brt_outcome, ensure_ascii=False)),
            )
            self._brt_conn.execute(
                "UPDATE brt_edition_ledger SET brt_generation = ?, brt_updated_at = ? WHERE brt_domain_slot = ?",
                (brt_next, brt_at, "catalog"),
            )
            self._brt_conn.execute(
                "UPDATE brt_notice_announcements SET brt_status = ?, brt_updated_at = ? WHERE brt_announcement_id = ?",
                ("retracted", brt_at, brt_aid),
            )
            self._brt_conn.execute(
                "INSERT INTO brt_runtime_state (brt_state_key, brt_state_json, brt_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(brt_state_key) DO UPDATE SET brt_state_json=excluded.brt_state_json, brt_updated_at=excluded.brt_updated_at",
                (
                    f"brt_retract_key:{brt_key}",
                    json.dumps({"announcement_id": brt_aid, "catalog_generation": brt_next}, ensure_ascii=False),
                    brt_at,
                ),
            )
            self._save_brt_snapshot(brt_next, f"retract:{brt_aid}", brt_at)
        return LockNoticeRetractionSummary(
            brt_announcement_id=brt_aid,
            brt_applied=True,
            brt_already_retracted=False,
            brt_removed_row_n=brt_removed,
            brt_retained_correction_n=brt_retained,
            brt_suppressed_terms=tuple(brt_invalid),
            brt_catalog_generation=brt_next,
            brt_retracted_at=brt_at,
        )

    def _save_brt_snapshot(self, brt_gen: int, brt_act: str, brt_at: str) -> LockNoticeEditionRecord:
        brt_cur = self.list_brt_items()
        brt_blob = brt_serialize_catalog(brt_cur)
        self._brt_conn.execute(
            "INSERT OR REPLACE INTO brt_catalog_snapshots (brt_generation, brt_source_action, brt_updated_at, brt_snapshot_json) "
            "VALUES (?, ?, ?, ?)",
            (brt_gen, brt_act, brt_at, brt_blob),
        )
        return LockNoticeEditionRecord(brt_generation=brt_gen, brt_item_n=len(brt_cur), brt_source_action=brt_act, brt_pub_at=brt_at)

    def _upsert_brt_row(self, lock_entry: LockNoticeCatalogItem) -> None:
        self._brt_conn.execute(
            "INSERT INTO brt_active_lockways "
            "(lock_id, lockway_title, river_reach, lockway_code, lockway_tags_json, channel_depth_m, "
            "brt_base_score, lockway_exp_pos, lockway_is_new, brt_win_start, brt_win_end, lockway_meta_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(lock_id) DO UPDATE SET "
            "lockway_title=excluded.lockway_title, river_reach=excluded.river_reach, lockway_code=excluded.lockway_code, "
            "lockway_tags_json=excluded.lockway_tags_json, channel_depth_m=excluded.channel_depth_m, "
            "brt_base_score=excluded.brt_base_score, lockway_exp_pos=excluded.lockway_exp_pos, "
            "lockway_is_new=excluded.lockway_is_new, brt_win_start=excluded.brt_win_start, "
            "brt_win_end=excluded.brt_win_end, lockway_meta_json=excluded.lockway_meta_json",
            (
                lock_entry.lock_id,
                lock_entry.lockway_title,
                lock_entry.river_reach,
                lock_entry.lockway_code,
                json.dumps(list(lock_entry.brt_tags), ensure_ascii=False),
                lock_entry.channel_depth_m,
                lock_entry.brt_base_score,
                lock_entry.lockway_exp_pos,
                1 if lock_entry.lockway_is_new else 0,
                lock_entry.brt_win_start,
                lock_entry.brt_win_end,
                json.dumps(lock_entry.brt_meta, ensure_ascii=False),
            ),
        )

    def publish_brt_batch(self, brt_batch_id: str, brt_exp_gen: int, brt_at: str) -> LockNoticeEditionRecord:
        brt_live = self.current_brt_cat_gen()
        if int(brt_exp_gen) != brt_live:
            raise LockNoticeCatalogConflictError(f"LCK_STALE_GENERATION: expected={brt_exp_gen} live={brt_live}")
        brt_staged = self._brt_conn.execute(
            "SELECT brt_snapshot_json FROM brt_staged_lockways WHERE brt_batch_id = ? ORDER BY lock_id ASC",
            (brt_batch_id,),
        ).fetchall()
        if not brt_staged:
            raise ValueError(f"LCK_EMPTY_STAGE_BATCH: {brt_batch_id}")
        brt_retracted = self.list_brt_retracted_announcements()
        brt_skip = bool(brt_retracted) and self._brt_stage_has_retracted_row(brt_batch_id)
        with self._brt_conn:
            brt_has = self._brt_conn.execute("SELECT 1 FROM brt_catalog_snapshots WHERE brt_generation = ?", (brt_live,)).fetchone()
            if brt_has is None:
                self._save_brt_snapshot(brt_live, "baseline", brt_at)
            for (brt_pstr,) in brt_staged:
                lock_entry = brt_deserialize_catalog("[" + brt_pstr + "]")[0]
                self._upsert_brt_row(lock_entry)
            self._brt_conn.execute("DELETE FROM brt_staged_lockways WHERE brt_batch_id = ?", (brt_batch_id,))
            if brt_retracted:
                # 撤回即失效的闸名/标签不得因延迟发布而复活。
                self._brt_reapply_retractions_in_db()
            brt_next = brt_live + 1
            self._brt_conn.execute(
                "UPDATE brt_edition_ledger SET brt_generation = ?, brt_updated_at = ? WHERE brt_domain_slot = ?",
                (brt_next, brt_at, "catalog"),
            )
            brt_act = f"publish:{brt_batch_id}" + (":retracted_filtered" if brt_skip else "")
            return self._save_brt_snapshot(brt_next, brt_act, brt_at)

    def restore_brt_generation(self, brt_target_gen: int, brt_exp_gen: int, brt_at: str) -> LockNoticeEditionRecord:
        brt_live = self.current_brt_cat_gen()
        if int(brt_exp_gen) != brt_live:
            raise LockNoticeCatalogConflictError(f"LCK_STALE_GENERATION: expected={brt_exp_gen} live={brt_live}")
        brt_snap = self._brt_conn.execute(
            "SELECT brt_snapshot_json FROM brt_catalog_snapshots WHERE brt_generation = ?",
            (int(brt_target_gen),),
        ).fetchone()
        if brt_snap is None:
            raise ValueError(f"LCK_UNKNOWN_SNAPSHOT: {brt_target_gen}")
        lock_entries = brt_deserialize_catalog(brt_snap[0])
        with self._brt_conn:
            self._brt_conn.execute("DELETE FROM brt_active_lockways")
            for lock_entry in lock_entries:
                self._upsert_brt_row(lock_entry)
            if self.list_brt_retracted_announcements():
                # 回滚不得复活已随撤单失效的夜航闸名与标签。
                self._brt_reapply_retractions_in_db()
            brt_next = brt_live + 1
            self._brt_conn.execute(
                "UPDATE brt_edition_ledger SET brt_generation = ?, brt_updated_at = ? WHERE brt_domain_slot = ?",
                (brt_next, brt_at, "catalog"),
            )
            return self._save_brt_snapshot(brt_next, f"restore:{brt_target_gen}", brt_at)
