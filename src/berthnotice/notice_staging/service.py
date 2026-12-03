import json
import sqlite3
from typing import Any, Dict, List, Sequence

from berthnotice.notice_staging.contracts import LockNoticeCatalogItem, LockNoticeEditionRecord, LockNoticeStageSummary
from berthnotice.notice_staging.delta_commit import (
    brt_deserialize_catalog,
    brt_serialize_catalog,
    brt_validate_stage_rows,
)


class LockNoticeCatalogConflictError(RuntimeError):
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
        with self._brt_conn:
            brt_has = self._brt_conn.execute("SELECT 1 FROM brt_catalog_snapshots WHERE brt_generation = ?", (brt_live,)).fetchone()
            if brt_has is None:
                self._save_brt_snapshot(brt_live, "baseline", brt_at)
            for (brt_pstr,) in brt_staged:
                lock_entry = brt_deserialize_catalog("[" + brt_pstr + "]")[0]
                self._upsert_brt_row(lock_entry)
            self._brt_conn.execute("DELETE FROM brt_staged_lockways WHERE brt_batch_id = ?", (brt_batch_id,))
            brt_next = brt_live + 1
            self._brt_conn.execute(
                "UPDATE brt_edition_ledger SET brt_generation = ?, brt_updated_at = ? WHERE brt_domain_slot = ?",
                (brt_next, brt_at, "catalog"),
            )
            return self._save_brt_snapshot(brt_next, f"publish:{brt_batch_id}", brt_at)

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
            brt_next = brt_live + 1
            self._brt_conn.execute(
                "UPDATE brt_edition_ledger SET brt_generation = ?, brt_updated_at = ? WHERE brt_domain_slot = ?",
                (brt_next, brt_at, "catalog"),
            )
            return self._save_brt_snapshot(brt_next, f"restore:{brt_target_gen}", brt_at)
