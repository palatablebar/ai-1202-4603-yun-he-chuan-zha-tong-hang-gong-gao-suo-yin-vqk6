import sqlite3
from typing import Any, Dict, List, Optional, Sequence

from berthnotice.canal_parser.contracts import LockNoticeParsedQuery, LockNoticeTermRule
from berthnotice.canal_parser.voyage_terms import (
    brt_build_equivalence_classes,
    brt_detect_rule_overlaps,
    brt_merge_dialog_context,
    brt_rewrite_with_spans,
    brt_select_best_rules,
)


class LockNoticeLexiconService:
    def __init__(self, brt_conn: sqlite3.Connection) -> None:
        self._brt_conn = brt_conn

    def current_brt_lex_gen(self) -> int:
        brt_row = self._brt_conn.execute(
            "SELECT brt_generation FROM brt_edition_ledger WHERE brt_domain_slot = ?",
            ("lexicon",),
        ).fetchone()
        return int(brt_row[0]) if brt_row else 1

    def list_brt_rules(self) -> List[LockNoticeTermRule]:
        brt_rows = self._brt_conn.execute(
            "SELECT brt_rule_id, brt_alias_src, brt_canon_dst, brt_rule_prio, brt_equiv_grp, brt_eff_start, brt_eff_end "
            "FROM brt_lexicon_rules ORDER BY brt_rule_prio DESC, brt_rule_id ASC"
        ).fetchall()
        return [
            LockNoticeTermRule(
                brt_rule_id=r[0],
                brt_alias_src=r[1],
                brt_canon_dst=r[2],
                brt_rule_prio=int(r[3]),
                brt_equiv_grp=r[4],
                brt_eff_start=r[5],
                brt_eff_end=r[6],
            )
            for r in brt_rows
        ]

    def upsert_brt_rule(self, brt_payload: Dict[str, Any], brt_at: str) -> Dict[str, Any]:
        brt_rid = str(brt_payload.get("rule_id", "")).strip()
        brt_src = str(brt_payload.get("source", brt_payload.get("source_phrase", ""))).strip()
        brt_dst = str(brt_payload.get("canonical", brt_payload.get("canonical_phrase", ""))).strip()
        if not brt_rid or not brt_src or not brt_dst:
            raise ValueError("LCK_INVALID_LEXICON_RULE")
        brt_prio = int(brt_payload.get("priority", 10))
        brt_grp = str(brt_payload.get("equiv_group", "")).strip()
        brt_es = str(brt_payload.get("eff_start", "2026-01-01T00:00:00Z")).strip()
        brt_ee = str(brt_payload.get("eff_end", "2027-01-01T00:00:00Z")).strip()
        if brt_ee <= brt_es:
            raise ValueError("LCK_INVALID_EFFECTIVE_WINDOW")
        with self._brt_conn:
            self._brt_conn.execute(
                "INSERT INTO brt_lexicon_rules "
                "(brt_rule_id, brt_alias_src, brt_canon_dst, brt_rule_prio, brt_equiv_grp, brt_eff_start, brt_eff_end) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(brt_rule_id) DO UPDATE SET "
                "brt_alias_src=excluded.brt_alias_src, brt_canon_dst=excluded.brt_canon_dst, "
                "brt_rule_prio=excluded.brt_rule_prio, brt_equiv_grp=excluded.brt_equiv_grp, "
                "brt_eff_start=excluded.brt_eff_start, brt_eff_end=excluded.brt_eff_end",
                (brt_rid, brt_src, brt_dst, brt_prio, brt_grp, brt_es, brt_ee),
            )
            self._brt_conn.execute(
                "UPDATE brt_edition_ledger SET brt_generation = brt_generation + 1, brt_updated_at = ? WHERE brt_domain_slot = ?",
                (brt_at, "lexicon"),
            )
        brt_gen = self.current_brt_lex_gen()
        brt_ovs = brt_detect_rule_overlaps(self.list_brt_rules())
        return {
            "rule_id": brt_rid,
            "lexicon_generation": brt_gen,
            "overlap_count": len(brt_ovs),
            "overlaps": [o.serialize_brt_overlap() for o in brt_ovs],
        }

    def parse_brt_request(
        self,
        lockway_query: str,
        brt_at: str,
        brt_history: Optional[Sequence[str]] = None,
    ) -> LockNoticeParsedQuery:
        brt_rules = self.list_brt_rules()
        brt_amap = brt_select_best_rules(brt_rules, brt_at)
        brt_ntxt, brt_rtxt, brt_sp, brt_exp = brt_rewrite_with_spans(lockway_query, brt_amap)
        brt_carry = brt_merge_dialog_context(brt_exp, list(brt_history or ()))
        for brt_ct in brt_carry:
            if brt_ct not in brt_exp:
                brt_exp.append(brt_ct)
        brt_eq = brt_build_equivalence_classes(brt_rules)
        brt_ovs = brt_detect_rule_overlaps(brt_rules)
        return LockNoticeParsedQuery(
            lockway_query=lockway_query,
            brt_norm_query=brt_ntxt,
            brt_rewritten_query=brt_rtxt,
            brt_lex_gen=self.current_brt_lex_gen(),
            brt_spans=tuple(brt_sp),
            brt_terms=tuple(brt_exp),
            brt_equiv_map=brt_eq,
            brt_overlaps=tuple(brt_ovs),
            brt_carryover=brt_carry,
        )
