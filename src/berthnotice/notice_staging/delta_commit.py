import json
from typing import Any, Dict, List, Sequence, Tuple

from berthnotice.notice_staging.contracts import LockNoticeCatalogItem, LockNoticeRejectedRow

_BRT_EMPTY_SENTINELS = {"", "-", "n/a", "null", "none", "未知"}


def brt_validate_stage_rows(
    brt_raw_batch: Sequence[Dict[str, Any]],
) -> Tuple[List[LockNoticeCatalogItem], List[LockNoticeRejectedRow]]:
    brt_ok: List[LockNoticeCatalogItem] = []
    brt_bad: List[LockNoticeRejectedRow] = []
    brt_seen_keys = set()

    for brt_idx, brt_rec in enumerate(brt_raw_batch):
        if not isinstance(brt_rec, dict):
            brt_bad.append(LockNoticeRejectedRow(brt_idx, "", "LCK_MALFORMED_ROW", "lockway row must be dict"))
            continue
        brt_iid = str(brt_rec.get("lock_id", brt_rec.get("item_id", ""))).strip()
        brt_ttl = str(brt_rec.get("title", brt_rec.get("lockway_title", ""))).strip()
        brt_zn = str(brt_rec.get("river_reach", brt_rec.get("zone", ""))).strip()
        brt_cd = str(brt_rec.get("spec_code", brt_rec.get("code", ""))).strip()

        if brt_iid.lower() in _BRT_EMPTY_SENTINELS:
            brt_bad.append(LockNoticeRejectedRow(brt_idx, brt_iid, "LCK_MISSING_ID", "missing lock_id"))
            continue
        if brt_iid in brt_seen_keys:
            brt_bad.append(LockNoticeRejectedRow(brt_idx, brt_iid, "LCK_DUPLICATE_BATCH_ID", "duplicate lock_id"))
            continue
        if brt_ttl.lower() in _BRT_EMPTY_SENTINELS or brt_zn.lower() in _BRT_EMPTY_SENTINELS or brt_cd.lower() in _BRT_EMPTY_SENTINELS:
            brt_bad.append(LockNoticeRejectedRow(brt_idx, brt_iid, "LCK_MISSING_REQUIRED_FIELD", "lockway title/zone/code missing"))
            continue

        brt_rtags = brt_rec.get("tags", [])
        if not isinstance(brt_rtags, list) or not [t for t in brt_rtags if str(t).strip()]:
            brt_bad.append(LockNoticeRejectedRow(brt_idx, brt_iid, "LCK_EMPTY_TAGS", "lockway tags empty"))
            continue
        brt_tags = tuple(str(t).strip() for t in brt_rtags if str(t).strip())

        try:
            brt_mv = float(brt_rec.get("channel_depth_m", brt_rec.get("base_metric", -1.0)))
            brt_sv = float(brt_rec.get("brt_base_score", brt_rec.get("base_score", -1.0)))
            brt_ep = max(1, int(brt_rec.get("exposure_pos", 1)))
        except (TypeError, ValueError):
            brt_bad.append(LockNoticeRejectedRow(brt_idx, brt_iid, "LCK_INVALID_NUMERIC", "invalid channel_depth_m or score"))
            continue

        if brt_mv < 0.0:
            brt_bad.append(LockNoticeRejectedRow(brt_idx, brt_iid, "LCK_NEGATIVE_METRIC", f"channel_depth_m {brt_mv} < 0"))
            continue
        if not (0.0 <= brt_sv <= 1.0):
            brt_bad.append(LockNoticeRejectedRow(brt_idx, brt_iid, "LCK_SCORE_OUT_OF_RANGE", f"brt_base_score {brt_sv} out of range"))
            continue

        brt_ws = str(brt_rec.get("window_start", "2026-01-01T00:00:00Z")).strip()
        brt_we = str(brt_rec.get("window_end", "2027-06-01T00:00:00Z")).strip()
        if brt_we <= brt_ws:
            brt_bad.append(LockNoticeRejectedRow(brt_idx, brt_iid, "LCK_INVALID_WINDOW", "brt_win_end <= brt_win_start"))
            continue

        brt_std_keys = {
            "lock_id", "item_id", "title", "lockway_title", "river_reach", "zone",
            "spec_code", "code", "tags", "channel_depth_m", "base_metric",
            "brt_base_score", "base_score", "exposure_pos", "is_new",
            "window_start", "window_end", "extra_meta",
        }
        brt_meta = dict(brt_rec.get("extra_meta", {})) if isinstance(brt_rec.get("extra_meta"), dict) else {}
        for brt_mk, brt_mv2 in brt_rec.items():
            if brt_mk not in brt_std_keys:
                brt_meta[brt_mk] = brt_mv2

        brt_seen_keys.add(brt_iid)
        brt_ok.append(
            LockNoticeCatalogItem(
                lock_id=brt_iid,
                lockway_title=brt_ttl,
                river_reach=brt_zn,
                lockway_code=brt_cd,
                brt_tags=brt_tags,
                channel_depth_m=brt_mv,
                brt_base_score=brt_sv,
                lockway_exp_pos=brt_ep,
                lockway_is_new=bool(brt_rec.get("is_new", False)),
                brt_win_start=brt_ws,
                brt_win_end=brt_we,
                brt_meta=brt_meta,
            )
        )
    return brt_ok, brt_bad


def brt_serialize_catalog(lock_entries: Sequence[LockNoticeCatalogItem]) -> str:
    brt_ord = sorted(lock_entries, key=lambda x: x.lock_id)
    return json.dumps([it.serialize_brt_item() for it in brt_ord], ensure_ascii=False, sort_keys=True)


def brt_deserialize_catalog(brt_blob: str) -> List[LockNoticeCatalogItem]:
    brt_raw = json.loads(brt_blob)
    brt_out: List[LockNoticeCatalogItem] = []
    for brt_e in brt_raw:
        brt_out.append(
            LockNoticeCatalogItem(
                lock_id=str(brt_e["lock_id"]),
                lockway_title=str(brt_e["title"]),
                river_reach=str(brt_e["river_reach"]),
                lockway_code=str(brt_e["spec_code"]),
                brt_tags=tuple(brt_e["tags"]),
                channel_depth_m=float(brt_e["channel_depth_m"]),
                brt_base_score=float(brt_e["brt_base_score"]),
                lockway_exp_pos=int(brt_e.get("exposure_pos", 1)),
                lockway_is_new=bool(brt_e.get("is_new", False)),
                brt_win_start=str(brt_e["window_start"]),
                brt_win_end=str(brt_e["window_end"]),
                brt_meta=dict(brt_e.get("extra_meta", {})),
            )
        )
    return brt_out
