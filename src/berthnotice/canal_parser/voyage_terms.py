import re
import unicodedata
from typing import Dict, List, Sequence, Tuple

from berthnotice.canal_parser.contracts import (
    LockNoticeOverlapWarning,
    LockNoticeTermRule,
    LockNoticeTokenSpan,
)

_BRT_TOKEN_RE = re.compile(r"[0-9a-zA-Z\u4e00-\u9fff][0-9a-zA-Z\u4e00-\u9fff._/-]*")


def brt_project_nfkc_offsets(lockway_query: str) -> Tuple[List[Tuple[int, int]], str, List[str]]:
    brt_spans: List[Tuple[int, int]] = []
    brt_chars: List[str] = []
    brt_pos = 0
    brt_len = len(lockway_query)
    while brt_pos < brt_len:
        brt_end = brt_pos + 1
        while brt_end < brt_len and unicodedata.combining(lockway_query[brt_end]):
            brt_end += 1
        brt_cluster = lockway_query[brt_pos:brt_end]
        brt_nfkc = unicodedata.normalize("NFKC", brt_cluster)
        brt_bare = "".join(ch for ch in brt_nfkc if not unicodedata.combining(ch))
        brt_low = brt_bare.lower()
        for brt_ch in brt_low:
            brt_chars.append(brt_ch)
            brt_spans.append((brt_pos, brt_end))
        brt_pos = brt_end
    return brt_spans, "".join(brt_chars), brt_chars


def brt_detect_rule_overlaps(brt_rules: Sequence[LockNoticeTermRule]) -> List[LockNoticeOverlapWarning]:
    brt_grouped: Dict[str, List[LockNoticeTermRule]] = {}
    for brt_rule in brt_rules:
        _, brt_k, _ = brt_project_nfkc_offsets(brt_rule.brt_alias_src)
        brt_grouped.setdefault(brt_k.strip(), []).append(brt_rule)
    brt_warns: List[LockNoticeOverlapWarning] = []
    for brt_src in sorted(brt_grouped):
        brt_ord = sorted(brt_grouped[brt_src], key=lambda r: (r.brt_eff_start, r.brt_eff_end, r.brt_rule_id))
        for brt_i in range(len(brt_ord)):
            brt_l = brt_ord[brt_i]
            for brt_j in range(brt_i + 1, len(brt_ord)):
                brt_r = brt_ord[brt_j]
                if brt_r.brt_eff_start < brt_l.brt_eff_end and brt_l.brt_eff_start < brt_r.brt_eff_end:
                    if brt_l.brt_canon_dst != brt_r.brt_canon_dst:
                        brt_warns.append(
                            LockNoticeOverlapWarning(
                                brt_alias_src=brt_src,
                                brt_first_rule=brt_l.brt_rule_id,
                                brt_second_rule=brt_r.brt_rule_id,
                                brt_ov_start=max(brt_l.brt_eff_start, brt_r.brt_eff_start),
                                brt_ov_end=min(brt_l.brt_eff_end, brt_r.brt_eff_end),
                            )
                        )
    return brt_warns


def brt_build_equivalence_classes(brt_rules: Sequence[LockNoticeTermRule]) -> Dict[str, Tuple[str, ...]]:
    brt_parent: Dict[str, str] = {}

    def brt_find(brt_node: str) -> str:
        while brt_parent[brt_node] != brt_node:
            brt_parent[brt_node] = brt_parent[brt_parent[brt_node]]
            brt_node = brt_parent[brt_node]
        return brt_node

    def brt_unite(brt_a: str, brt_b: str) -> None:
        brt_parent.setdefault(brt_a, brt_a)
        brt_parent.setdefault(brt_b, brt_b)
        brt_ra, brt_rb = brt_find(brt_a), brt_find(brt_b)
        if brt_ra != brt_rb:
            if brt_ra < brt_rb:
                brt_parent[brt_rb] = brt_ra
            else:
                brt_parent[brt_ra] = brt_rb

    for brt_rule in sorted(brt_rules, key=lambda r: r.brt_rule_id):
        _, brt_sn, _ = brt_project_nfkc_offsets(brt_rule.brt_alias_src)
        _, brt_cn, _ = brt_project_nfkc_offsets(brt_rule.brt_canon_dst)
        brt_sc, brt_cc = brt_sn.strip(), brt_cn.strip()
        if brt_sc and brt_cc:
            brt_unite(brt_sc, brt_cc)
            if brt_rule.brt_equiv_grp:
                brt_unite(brt_rule.brt_equiv_grp.lower(), brt_cc)

    brt_buckets: Dict[str, List[str]] = {}
    for brt_node in sorted(brt_parent):
        brt_buckets.setdefault(brt_find(brt_node), []).append(brt_node)
    brt_classes: Dict[str, Tuple[str, ...]] = {}
    for brt_members in brt_buckets.values():
        brt_sorted_m = tuple(sorted(set(brt_members)))
        brt_classes[brt_sorted_m[0]] = brt_sorted_m
    return brt_classes


def brt_select_best_rules(brt_rules: Sequence[LockNoticeTermRule], brt_at: str) -> Dict[str, LockNoticeTermRule]:
    brt_active: Dict[str, List[LockNoticeTermRule]] = {}
    for brt_rule in brt_rules:
        if brt_rule.brt_eff_start <= brt_at < brt_rule.brt_eff_end:
            _, brt_ns, _ = brt_project_nfkc_offsets(brt_rule.brt_alias_src)
            brt_key = brt_ns.strip()
            if brt_key:
                brt_active.setdefault(brt_key, []).append(brt_rule)
    brt_chosen: Dict[str, LockNoticeTermRule] = {}
    for brt_key, brt_cands in brt_active.items():
        brt_ranked = sorted(brt_cands, key=lambda r: (-r.brt_rule_prio, r.brt_rule_id))
        brt_chosen[brt_key] = brt_ranked[0]
    return brt_chosen


def brt_rewrite_with_spans(
    lockway_query: str,
    brt_active_map: Dict[str, LockNoticeTermRule],
) -> Tuple[str, str, List[LockNoticeTokenSpan], List[str]]:
    brt_cspans, brt_norm_txt, _ = brt_project_nfkc_offsets(lockway_query)
    brt_tok_spans: List[LockNoticeTokenSpan] = []
    brt_parts: List[str] = []
    brt_exp: List[str] = []
    brt_seen = set()

    for brt_m in _BRT_TOKEN_RE.finditer(brt_norm_txt):
        brt_ns, brt_ne = brt_m.start(), brt_m.end()
        if brt_ns >= len(brt_cspans) or brt_ne - 1 >= len(brt_cspans):
            continue
        brt_os = brt_cspans[brt_ns][0]
        brt_oe = brt_cspans[brt_ne - 1][1]
        brt_surf = lockway_query[brt_os:brt_oe]
        brt_tn = brt_m.group(0)
        brt_hit_rule = brt_active_map.get(brt_tn)
        if brt_hit_rule is None:
            for brt_sk in sorted(brt_active_map, key=lambda k: (-len(k), k)):
                if brt_sk in brt_tn:
                    brt_hit_rule = brt_active_map[brt_sk]
                    break
        if brt_hit_rule is not None:
            _, brt_cn, _ = brt_project_nfkc_offsets(brt_hit_rule.brt_canon_dst)
            brt_rw = brt_cn.strip()
            brt_rid = brt_hit_rule.brt_rule_id
        else:
            brt_rw = brt_tn
            brt_rid = ""
        brt_tok_spans.append(
            LockNoticeTokenSpan(
                brt_surface=brt_surf,
                brt_normalized=brt_tn,
                brt_orig_start=brt_os,
                brt_orig_end=brt_oe,
                brt_rewritten=brt_rw,
                brt_rule_id=brt_rid,
            )
        )
        brt_parts.append(brt_rw)
        for brt_w in brt_rw.split():
            if brt_w and brt_w not in brt_seen:
                brt_seen.add(brt_w)
                brt_exp.append(brt_w)
        if brt_tn and brt_tn not in brt_seen:
            brt_seen.add(brt_tn)
            brt_exp.append(brt_tn)

    return brt_norm_txt, " ".join(brt_parts), brt_tok_spans, brt_exp


def brt_merge_dialog_context(brt_cur_terms: List[str], brt_history: List[str]) -> Tuple[str, ...]:
    brt_extra: List[str] = []
    for brt_hint in brt_history[:2]:
        brt_clean = brt_hint.strip()
        if brt_clean and brt_clean not in brt_cur_terms:
            brt_extra.append(brt_clean)
    return tuple(brt_extra)

