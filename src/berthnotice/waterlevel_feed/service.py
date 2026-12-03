import sqlite3
from typing import Any, Dict, List, Sequence

from berthnotice.notice_staging.contracts import LockNoticeCatalogItem
from berthnotice.waterlevel_feed.contracts import LockNoticeSignalBundle, LockNoticeTelemetryPoint
from berthnotice.waterlevel_feed.gauge_history import (
    brt_compute_srm_guardrail,
    brt_convert_to_canonical_unit,
    brt_resolve_point_in_time_signals,
)


class LockNoticeTelemetryService:
    def __init__(self, brt_conn: sqlite3.Connection) -> None:
        self._brt_conn = brt_conn

    def current_brt_tel_gen(self) -> int:
        brt_row = self._brt_conn.execute(
            "SELECT brt_generation FROM brt_edition_ledger WHERE brt_domain_slot = ?",
            ("telemetry",),
        ).fetchone()
        return int(brt_row[0]) if brt_row else 1

    def active_brt_schema(self) -> str:
        brt_row = self._brt_conn.execute(
            "SELECT brt_state_json FROM brt_runtime_state WHERE brt_state_key = ?",
            ("brt_telemetry_schema",),
        ).fetchone()
        return str(brt_row[0]) if brt_row else "v2"

    def list_brt_points(self) -> List[LockNoticeTelemetryPoint]:
        brt_rows = self._brt_conn.execute(
            "SELECT lock_id, brt_obs_val, brt_obs_unit, brt_schema_ver, brt_sampled_at, brt_arrived_at, brt_exp_arm, brt_arm_impr, brt_arm_fail "
            "FROM brt_telemetry_feed ORDER BY brt_sampled_at ASC, brt_arrived_at ASC"
        ).fetchall()
        return [
            LockNoticeTelemetryPoint(
                lock_id=r[0],
                brt_obs_val=float(r[1]),
                brt_obs_unit=r[2],
                brt_schema_ver=r[3],
                brt_sampled_at=r[4],
                brt_arrived_at=r[5],
                brt_exp_arm=r[6],
                brt_arm_impr=int(r[7]),
                brt_arm_fail=int(r[8]),
            )
            for r in brt_rows
        ]

    def ingest_brt_point(self, brt_payload: Dict[str, Any], brt_at: str) -> Dict[str, Any]:
        brt_tid = str(brt_payload.get("lock_id", brt_payload.get("item_id", ""))).strip()
        brt_u = str(brt_payload.get("unit", "m")).strip()
        brt_sv = str(brt_payload.get("schema_ver", "v2")).strip()
        brt_sa = str(brt_payload.get("sampled_at", brt_at)).strip()
        brt_ia = str(brt_payload.get("ingested_at", brt_at)).strip()
        brt_rv = float(brt_payload.get("value", brt_payload.get("raw_value", 0.0)))
        brt_cv, brt_cu = brt_convert_to_canonical_unit(brt_rv, brt_u)
        brt_arm = str(brt_payload.get("arm", "")).strip()
        brt_exp = int(brt_payload.get("exposures", 0))
        brt_fl = int(brt_payload.get("failures", 0))
        if not brt_tid:
            raise ValueError("LCK_MISSING_TELEMETRY_ID")
        with self._brt_conn:
            self._brt_conn.execute(
                "INSERT INTO brt_telemetry_feed "
                "(lock_id, brt_obs_val, brt_obs_unit, brt_schema_ver, brt_sampled_at, brt_arrived_at, brt_exp_arm, brt_arm_impr, brt_arm_fail) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (brt_tid, brt_rv, brt_u, brt_sv, brt_sa, brt_ia, brt_arm, brt_exp, brt_fl),
            )
            self._brt_conn.execute(
                "INSERT INTO brt_runtime_state (brt_state_key, brt_state_json, brt_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(brt_state_key) DO UPDATE SET brt_state_json=excluded.brt_state_json, brt_updated_at=excluded.brt_updated_at",
                ("brt_telemetry_schema", brt_sv, brt_at),
            )
            self._brt_conn.execute(
                "UPDATE brt_edition_ledger SET brt_generation = brt_generation + 1, brt_updated_at = ? WHERE brt_domain_slot = ?",
                (brt_at, "telemetry"),
            )
        return {
            "lock_id": brt_tid,
            "canonical_value": brt_cv,
            "canonical_unit": brt_cu,
            "schema_ver": brt_sv,
            "telemetry_generation": self.current_brt_tel_gen(),
        }

    def resolve_brt_bundle(self, lock_entries: Sequence[LockNoticeCatalogItem], brt_at: str) -> LockNoticeSignalBundle:
        brt_readings = self.list_brt_points()
        brt_res = brt_resolve_point_in_time_signals(lock_entries, brt_readings, brt_at)
        brt_grd = brt_compute_srm_guardrail(brt_readings, brt_at)
        return LockNoticeSignalBundle(
            brt_tel_gen=self.current_brt_tel_gen(),
            brt_active_schema=self.active_brt_schema(),
            brt_signals=brt_res,
            brt_guardrail=brt_grd,
        )
