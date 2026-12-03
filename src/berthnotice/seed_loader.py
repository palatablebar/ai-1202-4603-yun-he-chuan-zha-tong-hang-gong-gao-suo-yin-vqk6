"""运河船闸通航公告索引基线样例数据与脏场景数据装载器。"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, Optional

DEFAULT_BRT_SEED_REL = Path("sample_data/baseline_seed.json")
DEFAULT_BRT_DIRTY_REL = Path("sample_data/dirty_scenario.json")


def locate_brt_asset(rel_path: Path) -> Path:
    """从当前工作目录或包上级目录定位样例 JSON 文件。"""
    if rel_path.is_file():
        return rel_path
    pkg_root = Path(__file__).resolve().parents[2]
    candidate = pkg_root / rel_path
    if candidate.is_file():
        return candidate
    raise FileNotFoundError(f"LCK_ASSET_NOT_FOUND:{rel_path}")


def load_brt_dirty_bundle(path: Optional[Path] = None) -> Dict[str, Any]:
    """读取脏数据演练包（含脏查询、零结果查询与含坏行的暂存批次）。"""
    target = Path(path) if path is not None else locate_brt_asset(DEFAULT_BRT_DIRTY_REL)
    return json.loads(target.read_text(encoding="utf-8"))


def _seed_brt_is_populated(conn: sqlite3.Connection) -> bool:
    row = conn.execute("SELECT COUNT(1) FROM brt_active_lockways").fetchone()
    return bool(row and int(row[0]) > 0)


def load_brt_baseline_seed(
    conn: sqlite3.Connection,
    seed_path: Optional[Path] = None,
    force: bool = False,
) -> Dict[str, Any]:
    """幂等装载运河船闸通航公告索引基线词典、主目录、限制项、授权与遥测读数。"""
    if _seed_brt_is_populated(conn) and not force:
        cat_cnt = int(conn.execute("SELECT COUNT(1) FROM brt_active_lockways").fetchone()[0])
        return {"seeded": False, "reason": "already_populated", "lockways_count": cat_cnt}

    target = Path(seed_path) if seed_path is not None else locate_brt_asset(DEFAULT_BRT_SEED_REL)
    payload = json.loads(target.read_text(encoding="utf-8"))
    init_at = str(payload.get("seeded_at", "2026-12-01T00:00:00Z"))

    with conn:
        if force:
            for tbl in (
                "brt_lexicon_rules",
                "brt_active_lockways",
                "brt_staged_lockways",
                "brt_catalog_snapshots",
                "brt_restriction_rules",
                "brt_telemetry_feed",
                "brt_issued_receipts",
                "brt_runtime_state",
                "brt_notice_announcements",
                "brt_retraction_ledger",
            ):
                conn.execute(f"DELETE FROM {tbl}")
            for slot in ("lexicon", "catalog", "restriction", "telemetry"):
                conn.execute(
                    "INSERT OR REPLACE INTO brt_edition_ledger (brt_domain_slot, brt_generation, brt_updated_at) VALUES (?, ?, ?)",
                    (slot, 1, init_at),
                )

        for rule in payload.get("lexicon", []):
            conn.execute(
                "INSERT OR REPLACE INTO brt_lexicon_rules "
                "(brt_rule_id, brt_alias_src, brt_canon_dst, brt_rule_prio, brt_equiv_grp, brt_eff_start, brt_eff_end) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    str(rule["rule_id"]),
                    str(rule["source"]),
                    str(rule["canonical"]),
                    int(rule.get("priority", 10)),
                    str(rule.get("equiv_group", "")),
                    str(rule.get("eff_start", "2026-01-01T00:00:00Z")),
                    str(rule.get("eff_end", "2027-01-01T00:00:00Z")),
                ),
            )

        snapshot_items = []
        for row in payload.get("items", []):
            extra = dict(row.get("extra_meta", {}))
            tags = list(row.get("tags", []))
            conn.execute(
                "INSERT OR REPLACE INTO brt_active_lockways "
                "(lock_id, lockway_title, river_reach, lockway_code, lockway_tags_json, channel_depth_m, "
                "brt_base_score, lockway_exp_pos, lockway_is_new, brt_win_start, brt_win_end, lockway_meta_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    str(row["item_id"]),
                    str(row["title"]),
                    str(row["zone"]),
                    str(row["code"]),
                    json.dumps(tags, ensure_ascii=False),
                    float(row["base_metric"]),
                    float(row["base_score"]),
                    int(row.get("exposure_pos", 1)),
                    1 if row.get("is_new", False) else 0,
                    str(row.get("window_start", "2026-01-01T00:00:00Z")),
                    str(row.get("window_end", "2027-06-01T00:00:00Z")),
                    json.dumps(extra, ensure_ascii=False),
                ),
            )
            snapshot_items.append(
                {
                    "lock_id": str(row["item_id"]),
                    "title": str(row["title"]),
                    "river_reach": str(row["zone"]),
                    "spec_code": str(row["code"]),
                    "tags": tags,
                    "channel_depth_m": float(row["base_metric"]),
                    "brt_base_score": float(row["base_score"]),
                    "exposure_pos": int(row.get("exposure_pos", 1)),
                    "is_new": bool(row.get("is_new", False)),
                    "window_start": str(row.get("window_start", "2026-01-01T00:00:00Z")),
                    "window_end": str(row.get("window_end", "2027-06-01T00:00:00Z")),
                    "extra_meta": extra,
                }
            )

        conn.execute(
            "INSERT OR REPLACE INTO brt_catalog_snapshots (brt_generation, brt_source_action, brt_updated_at, brt_snapshot_json) "
            "VALUES (?, ?, ?, ?)",
            (1, "seed_baseline", init_at, json.dumps(snapshot_items, ensure_ascii=False)),
        )

        for rest in payload.get("restrictions", []):
            conn.execute(
                "INSERT OR REPLACE INTO brt_restriction_rules "
                "(lock_id, brt_block_reason, brt_win_start, brt_win_end, brt_is_blocked) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    str(rest["item_id"]),
                    str(rest.get("reason", "LCK_HOLD")),
                    str(rest.get("win_start", "2026-01-01T00:00:00Z")),
                    str(rest.get("win_end", "2027-01-01T00:00:00Z")),
                    1 if rest.get("suspended", True) else 0,
                ),
            )

        for grant in payload.get("grants", []):
            uid = str(grant["user_id"]).strip()
            if uid:
                conn.execute(
                    "INSERT OR REPLACE INTO brt_runtime_state (brt_state_key, brt_state_json, brt_updated_at) "
                    "VALUES (?, ?, ?)",
                    (f"brt_grant:{uid}", json.dumps(grant, ensure_ascii=False), init_at),
                )

        for pt in payload.get("telemetry", []):
            conn.execute(
                "INSERT INTO brt_telemetry_feed "
                "(lock_id, brt_obs_val, brt_obs_unit, brt_schema_ver, brt_sampled_at, brt_arrived_at, "
                "brt_exp_arm, brt_arm_impr, brt_arm_fail) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    str(pt["item_id"]),
                    float(pt["value"]),
                    str(pt.get("unit", "m")),
                    str(pt.get("schema_ver", "v2")),
                    str(pt.get("sampled_at", init_at)),
                    str(pt.get("ingested_at", init_at)),
                    str(pt.get("arm", "")),
                    int(pt.get("exposures", 0)),
                    int(pt.get("failures", 0)),
                ),
            )

        for ann in payload.get("announcements", []):
            conn.execute(
                "INSERT OR REPLACE INTO brt_notice_announcements "
                "(brt_announcement_id, brt_batch_id, brt_status, brt_night_win_start, brt_night_win_end, "
                "brt_night_terms_json, brt_created_at, brt_updated_at, brt_meta_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    str(ann["announcement_id"]),
                    str(ann.get("batch_id", "")),
                    str(ann.get("status", "open")),
                    str(ann.get("night_win_start", "2026-01-01T00:00:00Z")),
                    str(ann.get("night_win_end", "2027-01-01T00:00:00Z")),
                    json.dumps(list(ann.get("night_terms", [])), ensure_ascii=False),
                    str(ann.get("created_at", init_at)),
                    str(ann.get("created_at", init_at)),
                    json.dumps(dict(ann.get("extra_meta", {})), ensure_ascii=False),
                ),
            )

        conn.execute(
            "INSERT OR REPLACE INTO brt_runtime_state (brt_state_key, brt_state_json, brt_updated_at) VALUES (?, ?, ?)",
            ("brt_telemetry_schema", "v2", init_at),
        )

    return {
        "seeded": True,
        "lexicon_count": len(payload.get("lexicon", [])),
        "lockways_count": len(payload.get("items", [])),
        "restriction_count": len(payload.get("restrictions", [])),
        "telemetry_count": len(payload.get("telemetry", [])),
        "grant_count": len(payload.get("grants", [])),
        "announcement_count": len(payload.get("announcements", [])),
    }
