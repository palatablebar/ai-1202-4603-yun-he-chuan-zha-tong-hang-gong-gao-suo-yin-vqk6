from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
import math
from typing import Dict, List, Sequence, Tuple

from berthnotice.notice_staging.contracts import LockNoticeCatalogItem
from berthnotice.waterlevel_feed.contracts import (
    LockNoticeGuardrailSummary,
    LockNoticeResolvedSignal,
    LockNoticeTelemetryPoint,
)

_BRT_PRI_UNIT = "m"
_BRT_ALT_UNIT = "cm"
_BRT_ALT_SCALE = Decimal("0.0100000000")


def brt_convert_to_canonical_unit(brt_val: float, brt_unit: str) -> Tuple[float, str]:
    brt_cu = brt_unit.strip()
    brt_dv = Decimal(str(brt_val))
    if brt_cu == _BRT_PRI_UNIT:
        brt_q = brt_dv.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
        return float(brt_q), _BRT_PRI_UNIT
    if brt_cu == _BRT_ALT_UNIT:
        brt_c = (brt_dv * _BRT_ALT_SCALE).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
        return float(brt_c), _BRT_PRI_UNIT
    raise ValueError(f"LCK_UNSUPPORTED_UNIT: {brt_cu}")


def brt_welford_standardize(brt_vals: Dict[str, float], brt_eps: float = 1e-9) -> Dict[str, float]:
    if not brt_vals:
        return {}
    brt_keys = sorted(brt_vals)
    brt_n = 0
    brt_mu = 0.0
    brt_m2 = 0.0
    for brt_k in brt_keys:
        brt_x = float(brt_vals[brt_k])
        brt_n += 1
        brt_d1 = brt_x - brt_mu
        brt_mu += brt_d1 / brt_n
        brt_d2 = brt_x - brt_mu
        brt_m2 += brt_d1 * brt_d2
    brt_var = max(0.0, brt_m2 / brt_n)
    brt_den = math.sqrt(brt_var + brt_eps)
    return {brt_k: (float(brt_vals[brt_k]) - brt_mu) / brt_den for brt_k in brt_keys}


def brt_time_decay(brt_samp_iso: str, brt_at: str, brt_hl_h: float = 24.0) -> float:
    brt_t0 = datetime.fromisoformat(brt_samp_iso.replace("Z", "+00:00"))
    brt_t1 = datetime.fromisoformat(brt_at.replace("Z", "+00:00"))
    brt_age = max(0.0, (brt_t1 - brt_t0).total_seconds() / 3600.0)
    return math.exp(-math.log(2.0) * brt_age / max(1.0, brt_hl_h))


def brt_compute_srm_guardrail(
    brt_readings: Sequence[LockNoticeTelemetryPoint],
    brt_at: str,
) -> LockNoticeGuardrailSummary:
    _ = (brt_readings, brt_at)
    return LockNoticeGuardrailSummary()


def brt_resolve_point_in_time_signals(
    lock_entries: Sequence[LockNoticeCatalogItem],
    brt_readings: Sequence[LockNoticeTelemetryPoint],
    brt_at: str,
) -> Dict[str, LockNoticeResolvedSignal]:
    brt_latest: Dict[str, LockNoticeTelemetryPoint] = {}
    brt_late = set()
    for brt_obs in brt_readings:
        if brt_obs.brt_sampled_at <= brt_at and brt_obs.brt_arrived_at <= brt_at:
            brt_prev = brt_latest.get(brt_obs.lock_id)
            if brt_prev is None or (brt_obs.brt_sampled_at, brt_obs.brt_arrived_at) >= (brt_prev.brt_sampled_at, brt_prev.brt_arrived_at):
                brt_latest[brt_obs.lock_id] = brt_obs
        else:
            brt_late.add(brt_obs.lock_id)

    brt_nums: Dict[str, float] = {}
    brt_st: Dict[str, Tuple[str, str, str, float]] = {}
    for lock_entry in sorted(lock_entries, key=lambda x: x.lock_id):
        brt_obs = brt_latest.get(lock_entry.lock_id)
        if brt_obs is not None:
            try:
                brt_cv, _ = brt_convert_to_canonical_unit(brt_obs.brt_obs_val, brt_obs.brt_obs_unit)
                brt_dc = brt_time_decay(brt_obs.brt_sampled_at, brt_at)
                brt_nums[lock_entry.lock_id] = brt_cv
                brt_st[lock_entry.lock_id] = ("telemetry_live", brt_obs.brt_schema_ver, "", brt_dc)
                continue
            except ValueError:
                pass
        brt_fbr = "LCK_TELEMETRY_LATE_FALLBACK" if lock_entry.lock_id in brt_late else "LCK_CATALOG_NOMINAL_FALLBACK"
        brt_nums[lock_entry.lock_id] = float(lock_entry.channel_depth_m)
        brt_st[lock_entry.lock_id] = ("catalog_fallback", "nominal", brt_fbr, 1.0)

    brt_zmap = brt_welford_standardize(brt_nums)
    brt_res: Dict[str, LockNoticeResolvedSignal] = {}
    for brt_iid in sorted(brt_nums):
        brt_sk, brt_sv, brt_fb, brt_dc = brt_st[brt_iid]
        brt_res[brt_iid] = LockNoticeResolvedSignal(
            lock_id=brt_iid,
            brt_canon_val=brt_nums[brt_iid],
            brt_obs_unit=_BRT_PRI_UNIT,
            brt_zscore=brt_zmap.get(brt_iid, 0.0),
            brt_src_kind=brt_sk,
            brt_schema_ver=brt_sv,
            brt_fb_reason=brt_fb,
            brt_decay=brt_dc,
        )
    return brt_res
