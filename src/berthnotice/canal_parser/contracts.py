from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class LockNoticeTermRule:
    brt_rule_id: str
    brt_alias_src: str
    brt_canon_dst: str
    brt_rule_prio: int
    brt_equiv_grp: str
    brt_eff_start: str
    brt_eff_end: str

    def serialize_brt_rule(self) -> Dict[str, Any]:
        return {
            "rule_id": self.brt_rule_id,
            "source_phrase": self.brt_alias_src,
            "canonical_phrase": self.brt_canon_dst,
            "priority": self.brt_rule_prio,
            "equiv_group": self.brt_equiv_grp,
            "eff_start": self.brt_eff_start,
            "eff_end": self.brt_eff_end,
        }


@dataclass(frozen=True)
class LockNoticeTokenSpan:
    brt_surface: str
    brt_normalized: str
    brt_orig_start: int
    brt_orig_end: int
    brt_rewritten: str
    brt_rule_id: str = ""

    def serialize_brt_span(self) -> Dict[str, Any]:
        return {
            "surface": self.brt_surface,
            "normalized": self.brt_normalized,
            "orig_start": self.brt_orig_start,
            "orig_end": self.brt_orig_end,
            "rewritten": self.brt_rewritten,
            "rule_id": self.brt_rule_id,
        }


@dataclass(frozen=True)
class LockNoticeOverlapWarning:
    brt_alias_src: str
    brt_first_rule: str
    brt_second_rule: str
    brt_ov_start: str
    brt_ov_end: str

    def serialize_brt_overlap(self) -> Dict[str, Any]:
        return {
            "source_phrase": self.brt_alias_src,
            "first_rule_id": self.brt_first_rule,
            "second_rule_id": self.brt_second_rule,
            "overlap_start": self.brt_ov_start,
            "overlap_end": self.brt_ov_end,
        }


@dataclass(frozen=True)
class LockNoticeParsedQuery:
    lockway_query: str
    brt_norm_query: str
    brt_rewritten_query: str
    brt_lex_gen: int
    brt_spans: Tuple[LockNoticeTokenSpan, ...] = field(default_factory=tuple)
    brt_terms: Tuple[str, ...] = field(default_factory=tuple)
    brt_equiv_map: Dict[str, Tuple[str, ...]] = field(default_factory=dict)
    brt_overlaps: Tuple[LockNoticeOverlapWarning, ...] = field(default_factory=tuple)
    brt_carryover: Tuple[str, ...] = field(default_factory=tuple)

    def serialize_brt_query(self) -> Dict[str, Any]:
        return {
            "raw_text": self.lockway_query,
            "normalized_text": self.brt_norm_query,
            "rewritten_text": self.brt_rewritten_query,
            "lexicon_generation": self.brt_lex_gen,
            "spans": [sp.serialize_brt_span() for sp in self.brt_spans],
            "expanded_terms": list(self.brt_terms),
            "equivalence_classes": {k: list(v) for k, v in self.brt_equiv_map.items()},
            "overlaps": [ow.serialize_brt_overlap() for ow in self.brt_overlaps],
            "context_carryover": list(self.brt_carryover),
        }
