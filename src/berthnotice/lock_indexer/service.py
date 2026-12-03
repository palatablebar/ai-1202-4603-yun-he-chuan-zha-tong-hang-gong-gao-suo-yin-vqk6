from typing import Optional, Sequence

from berthnotice.canal_parser.contracts import LockNoticeParsedQuery
from berthnotice.notice_staging.contracts import LockNoticeCatalogItem
from berthnotice.draft_restriction.contracts import LockNoticeVisibilitySnapshot
from berthnotice.lock_indexer.contracts import LockNoticeRecallResult
from berthnotice.lock_indexer.reach_recall import brt_execute_recall


class LockNoticeRecallService:
    def retrieve_brt_candidates(
        self,
        brt_parsed: LockNoticeParsedQuery,
        lock_entries: Sequence[LockNoticeCatalogItem],
        brt_vis: LockNoticeVisibilitySnapshot,
        brt_tzone: str = "",
        brt_bscale: float = 1.0,
        brt_sscale: float = 1.0,
        brt_suppressed_terms: Optional[Sequence[str]] = None,
    ) -> LockNoticeRecallResult:
        brt_vset = set(brt_vis.brt_visible_ids)
        brt_vitems = [it for it in lock_entries if it.lock_id in brt_vset]
        return brt_execute_recall(
            brt_vis_items=brt_vitems,
            brt_qterms=brt_parsed.brt_terms,
            brt_tzone=brt_tzone,
            brt_all_masked=brt_vis.brt_all_masked,
            brt_mreason=brt_vis.brt_mask_reason,
            brt_bscale=brt_bscale,
            brt_sscale=brt_sscale,
            brt_suppressed_terms=tuple(brt_suppressed_terms or ()),
        )
