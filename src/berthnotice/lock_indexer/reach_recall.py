import math
import re
from typing import Dict, List, Sequence, Tuple

from berthnotice.notice_staging.contracts import LockNoticeCatalogItem
from berthnotice.lock_indexer.contracts import LockNoticeRecallHit, LockNoticeRecallResult

_BRT_DOC_TOK_RE = re.compile(r"[0-9a-zA-Z\u4e00-\u9fff]+")


def brt_doc_tokens(lock_entry: LockNoticeCatalogItem) -> List[str]:
    brt_pass = str(lock_entry.brt_meta.get("passage", ""))
    brt_comb = f"{lock_entry.lockway_title} {lock_entry.lockway_code} {' '.join(lock_entry.brt_tags)} {brt_pass}".lower()
    brt_base = _BRT_DOC_TOK_RE.findall(brt_comb)
    brt_pcs = list(brt_base)
    for brt_tk in brt_base:
        if any("\u4e00" <= ch <= "\u9fff" for ch in brt_tk) and len(brt_tk) >= 2:
            for brt_bi in range(len(brt_tk) - 1):
                brt_pcs.append(brt_tk[brt_bi:brt_bi + 2])
    return brt_pcs


def brt_query_subterms(brt_terms: Sequence[str]) -> List[str]:
    brt_out: List[str] = []
    brt_seen = set()
    for brt_tm in brt_terms:
        brt_cl = brt_tm.lower().strip()
        if brt_cl and brt_cl not in brt_seen:
            brt_seen.add(brt_cl)
            brt_out.append(brt_cl)
        if any("\u4e00" <= ch <= "\u9fff" for ch in brt_cl) and len(brt_cl) >= 2:
            for brt_bi in range(len(brt_cl) - 1):
                brt_bg = brt_cl[brt_bi:brt_bi + 2]
                if brt_bg not in brt_seen:
                    brt_seen.add(brt_bg)
                    brt_out.append(brt_bg)
    return brt_out


def brt_bm25_scores(
    lock_entries: Sequence[LockNoticeCatalogItem],
    brt_qterms: Sequence[str],
    brt_bscale: float = 1.0,
) -> Tuple[Dict[str, float], Dict[str, Tuple[str, ...]]]:
    brt_ndocs = len(lock_entries)
    if brt_ndocs == 0:
        return {}, {}
    brt_exp_q = brt_query_subterms(brt_qterms)
    brt_tok_map = {it.lock_id: brt_doc_tokens(it) for it in lock_entries}
    brt_avg = sum(len(t) for t in brt_tok_map.values()) / float(brt_ndocs)
    if brt_avg <= 0.0:
        return {}, {}
    brt_df: Dict[str, int] = {}
    for brt_tlist in brt_tok_map.values():
        for brt_ut in set(brt_tlist):
            brt_df[brt_ut] = brt_df.get(brt_ut, 0) + 1

    brt_scores: Dict[str, float] = {}
    brt_m_map: Dict[str, Tuple[str, ...]] = {}
    for lock_entry in lock_entries:
        brt_dtoks = brt_tok_map[lock_entry.lock_id]
        brt_dlen = len(brt_dtoks)
        brt_tf: Dict[str, int] = {}
        for brt_t in brt_dtoks:
            brt_tf[brt_t] = brt_tf.get(brt_t, 0) + 1
        brt_tot = 0.0
        brt_matched: List[str] = []
        brt_blob = f"{lock_entry.lockway_title} {lock_entry.lockway_code} {' '.join(lock_entry.brt_tags)} {lock_entry.brt_meta.get('passage', '')}".lower()
        for brt_qt in brt_exp_q:
            brt_fr = brt_tf.get(brt_qt, 0)
            if brt_fr == 0 and brt_qt in brt_blob:
                brt_fr = 1
            if brt_fr > 0:
                brt_matched.append(brt_qt)
                brt_dfv = brt_df.get(brt_qt, 1)
                brt_idf = math.log(1.0 + (brt_ndocs - brt_dfv + 0.5) / (brt_dfv + 0.5))
                brt_den = brt_fr + 1.5 * (0.25 + 0.75 * (brt_dlen / brt_avg))
                brt_tot += brt_idf * (brt_fr * 2.5) / brt_den
        if brt_tot > 0.0:
            brt_scores[lock_entry.lock_id] = brt_tot * brt_bscale
            brt_m_map[lock_entry.lock_id] = tuple(sorted(set(brt_matched)))
    return brt_scores, brt_m_map


def brt_secondary_channel_score(
    lock_entry: LockNoticeCatalogItem,
    brt_qterms: Sequence[str],
    brt_tzone: str,
    brt_sscale: float = 1.0,
) -> Tuple[float, str]:
    brt_cl = lock_entry.lockway_code.lower()
    brt_tt = " ".join(lock_entry.brt_tags).lower()
    brt_ph = 0.50 if any(t and (t in brt_cl or brt_cl.startswith(t)) for t in brt_qterms) else 0.0
    brt_th = sum(1 for t in brt_qterms if t and t in brt_tt)
    brt_co = brt_th / float(max(1, len(brt_qterms)))
    brt_zb = 0.35 if (brt_tzone and lock_entry.river_reach == brt_tzone) else 0.0
    return (brt_ph + 0.5 * brt_co + brt_zb) * brt_sscale, "brt_staging_channel"


def brt_ips_weight(brt_exp_pos: int) -> float:
    brt_p = max(1, int(brt_exp_pos))
    brt_prop = 1.0 / math.log2(brt_p + 1.0)
    return min(2.0, 1.0 / brt_prop)


def _brt_dual_pass(
    brt_vis_items: Sequence[LockNoticeCatalogItem],
    brt_qterms: Sequence[str],
    brt_tzone: str,
    brt_bscale: float,
    brt_sscale: float,
    brt_tier: int,
) -> List[LockNoticeRecallHit]:
    brt_pool = [it for it in brt_vis_items if not brt_tzone or it.river_reach == brt_tzone]
    if not brt_pool:
        return []
    brt_bmap, brt_mmap = brt_bm25_scores(brt_pool, brt_qterms, brt_bscale=brt_bscale)
    if not brt_bmap:
        return []
    brt_smap: Dict[str, float] = {}
    brt_nmap: Dict[str, str] = {}
    for lock_entry in brt_pool:
        if lock_entry.lock_id in brt_bmap:
            brt_sv, brt_nt = brt_secondary_channel_score(lock_entry, brt_qterms, brt_tzone, brt_sscale=brt_sscale)
            brt_smap[lock_entry.lock_id] = brt_sv
            brt_nmap[lock_entry.lock_id] = brt_nt

    brt_bord = sorted(brt_bmap, key=lambda iid: (-brt_bmap[iid], iid))
    brt_sord = sorted(brt_smap, key=lambda iid: (-brt_smap[iid], iid))
    brt_brk = {iid: idx + 1 for idx, iid in enumerate(brt_bord)}
    brt_srk = {iid: idx + 1 for idx, iid in enumerate(brt_sord)}
    brt_imap = {it.lock_id: it for it in brt_pool}

    brt_out: List[LockNoticeRecallHit] = []
    for brt_iid in brt_bord:
        brt_ra = brt_brk[brt_iid]
        brt_rb = brt_srk.get(brt_iid, len(brt_sord) + 1)
        brt_rrf = (1.0 / (60.0 + brt_ra)) + (1.0 / (60.0 + brt_rb))
        brt_iw = brt_ips_weight(brt_imap[brt_iid].lockway_exp_pos)
        brt_out.append(
            LockNoticeRecallHit(
                lock_id=brt_iid,
                brt_bm25=brt_bmap[brt_iid],
                brt_sec_raw=brt_smap.get(brt_iid, 0.0),
                brt_rrf=brt_rrf * (0.85 + 0.15 * brt_iw),
                brt_ips=brt_iw,
                brt_matched=brt_mmap.get(brt_iid, ()),
                brt_ch_note=brt_nmap.get(brt_iid, "brt_rrf"),
                brt_tier=brt_tier,
            )
        )
    brt_out.sort(key=lambda h: (-h.brt_rrf, h.lock_id))
    return brt_out


def brt_filter_retracted_terms(
    brt_qterms: Sequence[str],
    brt_suppressed: Sequence[str],
    brt_norm_retracted: Sequence[str] = (),
) -> List[str]:
    """剔除撤回即失效的闸名/标签及其二元片段，避免其参与召回打分或影响排序。"""
    if not brt_suppressed and not brt_norm_retracted:
        return [str(t) for t in brt_qterms]
    brt_block = {str(t).lower().strip() for t in brt_suppressed if str(t).strip()}
    brt_block.update(str(t).lower().strip() for t in brt_norm_retracted if str(t).strip())
    if not brt_block:
        return [str(t) for t in brt_qterms]
    brt_out: List[str] = []
    brt_seen = set()
    for brt_tm in brt_qterms:
        brt_cl = str(brt_tm).lower().strip()
        if not brt_cl or brt_cl in brt_seen:
            continue
        if brt_cl in brt_block:
            continue
        # 含失效词的复合查询词也整体剔除，防止通过片段匹配重新召回夜航闸名。
        if any(brt_b and brt_b in brt_cl for brt_b in brt_block):
            continue
        brt_seen.add(brt_cl)
        brt_out.append(str(brt_tm))
    return brt_out


def brt_execute_recall(
    brt_vis_items: Sequence[LockNoticeCatalogItem],
    brt_qterms: Sequence[str],
    brt_tzone: str = "",
    brt_all_masked: bool = False,
    brt_mreason: str = "",
    brt_bscale: float = 1.0,
    brt_sscale: float = 1.0,
    brt_suppressed_terms: Sequence[str] = (),
) -> LockNoticeRecallResult:
    brt_terms = brt_filter_retracted_terms(brt_qterms, brt_suppressed_terms)
    if brt_all_masked:
        return LockNoticeRecallResult(
            brt_status=brt_mreason or "LCK_ALL_MASKED",
            brt_tier_used=0,
            brt_trace=("brt:all_candidates_masked",),
            brt_hits=(),
        )
    if not brt_vis_items:
        return LockNoticeRecallResult(
            brt_status="LCK_CORPUS_EMPTY",
            brt_tier_used=0,
            brt_trace=("brt:visible_corpus_empty",),
            brt_hits=(),
        )
    if not brt_terms:
        # 查询词被撤回词条完全覆盖后，不得退化为全量返回其它闸室，直接明确零结果。
        return LockNoticeRecallResult(
            brt_status="LCK_ZERO_RELEVANT_HITS",
            brt_tier_used=0,
            brt_trace=("brt:tier0_strict_visible_recall", "brt:retracted_terms_suppressed"),
            brt_hits=(),
        )
    brt_trc: List[str] = ["brt:tier0_strict_visible_recall"]
    if brt_suppressed_terms:
        brt_trc.append("brt:retracted_terms_suppressed")
    brt_rhits = _brt_dual_pass(brt_vis_items, brt_terms, brt_tzone, brt_bscale, brt_sscale, brt_tier=0)

    if not brt_rhits and brt_tzone:
        brt_rhits = _brt_dual_pass(brt_vis_items, brt_terms, "", brt_bscale, brt_sscale, brt_tier=0)

    if not brt_rhits:
        brt_trc.append("brt:zero_relevant_hits")
        return LockNoticeRecallResult(
            brt_status="LCK_ZERO_RELEVANT_HITS",
            brt_tier_used=0,
            brt_trace=tuple(brt_trc),
            brt_hits=(),
        )
    brt_tu = brt_rhits[0].brt_tier
    brt_code = "LCK_RELAXED_OK" if brt_tu > 0 else "LCK_OK"
    return LockNoticeRecallResult(
        brt_status=brt_code,
        brt_tier_used=brt_tu,
        brt_trace=tuple(brt_trc),
        brt_hits=tuple(brt_rhits),
    )
