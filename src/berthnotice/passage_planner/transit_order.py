import hashlib
import math
from typing import Dict, List, Sequence, Tuple

from berthnotice.notice_staging.contracts import LockNoticeCatalogItem
from berthnotice.lock_indexer.contracts import LockNoticeRecallHit
from berthnotice.waterlevel_feed.contracts import LockNoticeResolvedSignal
from berthnotice.passage_planner.contracts import LockNoticeRankedEntry


def brt_stable_softmax(brt_logits: Sequence[float], brt_temp: float = 1.0) -> List[float]:
    if not brt_logits:
        return []
    brt_t = max(1e-6, float(brt_temp))
    brt_sc = [float(x) / brt_t for x in brt_logits]
    brt_pk = max(brt_sc)
    brt_ex = [math.exp(x - brt_pk) for x in brt_sc]
    brt_dn = sum(brt_ex)
    if brt_dn <= 0.0:
        return [1.0 / len(brt_logits) for _ in brt_logits]
    return [v / brt_dn for v in brt_ex]


def brt_select_entries(
    brt_hits: Sequence[LockNoticeRecallHit],
    brt_imap: Dict[str, LockNoticeCatalogItem],
    brt_smap: Dict[str, LockNoticeResolvedSignal],
    brt_limit: int,
) -> List[LockNoticeRankedEntry]:
    brt_sc: List[Tuple[float, LockNoticeCatalogItem, LockNoticeRecallHit, LockNoticeResolvedSignal]] = []
    for brt_hit in brt_hits:
        lock_entry = brt_imap[brt_hit.lock_id]
        brt_sig = brt_smap[brt_hit.lock_id]
        brt_tp = brt_hit.brt_tier * 0.25
        brt_val = (brt_hit.brt_rrf * 32.0) + (lock_entry.brt_base_score * 1.2) + max(-0.4, min(0.4, brt_sig.brt_zscore * 0.15)) - brt_tp
        brt_sc.append((brt_val, lock_entry, brt_hit, brt_sig))
    brt_sc.sort(key=lambda r: (-r[0], r[1].lock_id))
    brt_prs = brt_stable_softmax([r[0] for r in brt_sc], brt_temp=1.0)
    brt_res: List[LockNoticeRankedEntry] = []
    for brt_idx, (brt_val, lock_entry, brt_hit, brt_sig) in enumerate(brt_sc[:brt_limit]):
        brt_rsn = "LCK_RELAXED_RANKED" if brt_hit.brt_tier > 0 else "LCK_DIRECT_RANKED"
        brt_res.append(
            LockNoticeRankedEntry(
                lock_id=lock_entry.lock_id,
                lockway_title=lock_entry.lockway_title,
                river_reach=lock_entry.river_reach,
                brt_score=brt_val,
                brt_prob=brt_prs[brt_idx],
                brt_sig_val=brt_sig.brt_canon_val,
                brt_sig_src=brt_sig.brt_src_kind,
                brt_fb_reason=brt_sig.brt_fb_reason,
                brt_dec_reason=brt_rsn,
            )
        )
    return brt_res

