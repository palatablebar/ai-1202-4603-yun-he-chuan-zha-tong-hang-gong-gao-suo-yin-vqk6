"""运河船闸通航公告索引 SQLite WAL 持久化存储层。"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Dict, Optional, Tuple

DEFAULT_BRT_DB_REL = Path("data/berthnotice_ledger.sqlite3")
BRT_EDITION_SLOTS: Tuple[str, ...] = ("lexicon", "catalog", "restriction", "telemetry")


def resolve_brt_db_path(explicit_path: Optional[str] = None) -> Path:
    """按参数与环境变量 BERTHNOTICE_DB_PATH 解析 SQLite 数据库文件路径。"""
    raw_path = explicit_path or os.environ.get("BERTHNOTICE_DB_PATH", "").strip()
    if raw_path:
        return Path(raw_path).expanduser()
    return DEFAULT_BRT_DB_REL


def _build_brt_schema_statements() -> Tuple[str, ...]:
    """构造运河船闸通航公告索引所需的 9 张业务与版本台账表 DDL。"""
    return (
        """
        CREATE TABLE IF NOT EXISTS brt_edition_ledger (
            brt_domain_slot TEXT PRIMARY KEY,
            brt_generation INTEGER NOT NULL,
            brt_updated_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS brt_lexicon_rules (
            brt_rule_id TEXT PRIMARY KEY,
            brt_alias_src TEXT NOT NULL,
            brt_canon_dst TEXT NOT NULL,
            brt_rule_prio INTEGER NOT NULL,
            brt_equiv_grp TEXT NOT NULL,
            brt_eff_start TEXT NOT NULL,
            brt_eff_end TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS brt_active_lockways (
            lock_id TEXT PRIMARY KEY,
            lockway_title TEXT NOT NULL,
            river_reach TEXT NOT NULL,
            lockway_code TEXT NOT NULL,
            lockway_tags_json TEXT NOT NULL,
            channel_depth_m REAL NOT NULL,
            brt_base_score REAL NOT NULL,
            lockway_exp_pos INTEGER NOT NULL,
            lockway_is_new INTEGER NOT NULL,
            brt_win_start TEXT NOT NULL,
            brt_win_end TEXT NOT NULL,
            lockway_meta_json TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS brt_staged_lockways (
            brt_batch_id TEXT NOT NULL,
            lock_id TEXT NOT NULL,
            brt_snapshot_json TEXT NOT NULL,
            brt_updated_at TEXT NOT NULL,
            PRIMARY KEY (brt_batch_id, lock_id)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS brt_catalog_snapshots (
            brt_generation INTEGER PRIMARY KEY,
            brt_source_action TEXT NOT NULL,
            brt_updated_at TEXT NOT NULL,
            brt_snapshot_json TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS brt_notice_announcements (
            brt_announcement_id TEXT PRIMARY KEY,
            brt_batch_id TEXT NOT NULL,
            brt_status TEXT NOT NULL,
            brt_night_win_start TEXT NOT NULL,
            brt_night_win_end TEXT NOT NULL,
            brt_night_terms_json TEXT NOT NULL,
            brt_created_at TEXT NOT NULL,
            brt_updated_at TEXT NOT NULL,
            brt_meta_json TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS brt_retraction_ledger (
            brt_announcement_id TEXT PRIMARY KEY,
            brt_retracted_at TEXT NOT NULL,
            brt_catalog_generation INTEGER NOT NULL,
            brt_outcome_json TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS brt_restriction_rules (
            lock_id TEXT NOT NULL,
            brt_block_reason TEXT NOT NULL,
            brt_win_start TEXT NOT NULL,
            brt_win_end TEXT NOT NULL,
            brt_is_blocked INTEGER NOT NULL,
            PRIMARY KEY (lock_id, brt_win_start)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS brt_telemetry_feed (
            lock_id TEXT NOT NULL,
            brt_obs_val REAL NOT NULL,
            brt_obs_unit TEXT NOT NULL,
            brt_schema_ver TEXT NOT NULL,
            brt_sampled_at TEXT NOT NULL,
            brt_arrived_at TEXT NOT NULL,
            brt_exp_arm TEXT NOT NULL,
            brt_arm_impr INTEGER NOT NULL,
            brt_arm_fail INTEGER NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS brt_issued_receipts (
            brt_receipt_id TEXT PRIMARY KEY,
            brt_issued_at TEXT NOT NULL,
            brt_query_text TEXT NOT NULL,
            brt_outcome_code TEXT NOT NULL,
            brt_editions_json TEXT NOT NULL,
            brt_edition_digest TEXT NOT NULL,
            brt_result_ids_json TEXT NOT NULL,
            brt_feedback_cnt INTEGER NOT NULL DEFAULT 0
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS brt_runtime_state (
            brt_state_key TEXT PRIMARY KEY,
            brt_state_json TEXT NOT NULL,
            brt_updated_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_brt_tel_item ON brt_telemetry_feed (lock_id, brt_sampled_at)",
        "CREATE INDEX IF NOT EXISTS idx_brt_rest_item ON brt_restriction_rules (lock_id, brt_is_blocked)",
    )


class CanalWalLedger:
    """管理运河船闸通航公告索引的 SQLite WAL 连接、表结构初始化与状态统计。"""

    def __init__(self, db_path: Path) -> None:
        self.brt_db_path = Path(db_path)
        self.brt_db_path.parent.mkdir(parents=True, exist_ok=True)
        self._brt_conn: sqlite3.Connection = sqlite3.connect(
            str(self.brt_db_path),
            check_same_thread=False,
            timeout=15.0,
        )
        self._brt_conn.execute("PRAGMA journal_mode=WAL")
        self._brt_conn.execute("PRAGMA synchronous=NORMAL")
        self._brt_conn.execute("PRAGMA foreign_keys=ON")
        self._brt_conn.execute("PRAGMA busy_timeout=5000")
        self.initialize_brt_schema()

    @property
    def connection(self) -> sqlite3.Connection:
        return self._brt_conn

    def initialize_brt_schema(self, init_at: str = "2026-12-01T00:00:00Z") -> None:
        with self._brt_conn:
            for ddl_sql in _build_brt_schema_statements():
                self._brt_conn.execute(ddl_sql)
            for slot_name in BRT_EDITION_SLOTS:
                self._brt_conn.execute(
                    "INSERT OR IGNORE INTO brt_edition_ledger (brt_domain_slot, brt_generation, brt_updated_at) VALUES (?, ?, ?)",
                    (slot_name, 1, init_at),
                )

    def fetch_brt_counts(self) -> Dict[str, int]:
        """返回关键表当前记录数，用于健康检查与运维巡检。"""
        table_map = {
            "lexicon_rules": "brt_lexicon_rules",
            "lockways": "brt_active_lockways",
            "staged_rows": "brt_staged_lockways",
            "snapshots": "brt_catalog_snapshots",
            "restrictions": "brt_restriction_rules",
            "telemetry_points": "brt_telemetry_feed",
            "receipts": "brt_issued_receipts",
        }
        counts: Dict[str, int] = {}
        for label, tbl_name in table_map.items():
            row = self._brt_conn.execute(f"SELECT COUNT(1) FROM {tbl_name}").fetchone()
            counts[label] = int(row[0]) if row else 0
        return counts

    def read_brt_journal_mode(self) -> str:
        row = self._brt_conn.execute("PRAGMA journal_mode").fetchone()
        return str(row[0]).lower() if row else "unknown"

    def close(self) -> None:
        if self._brt_conn is not None:
            self._brt_conn.close()
