"""运河船闸通航公告索引主业务编排管道：串联 7 个独立子包并维护四维版本同步。"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from berthnotice.db_store import CanalWalLedger
from berthnotice.canal_parser.service import LockNoticeLexiconService
from berthnotice.notice_staging.service import LockNoticeCatalogConflictError, LockNoticeCatalogService
from berthnotice.draft_restriction.service import LockNoticeRestrictionService
from berthnotice.lock_indexer.service import LockNoticeRecallService
from berthnotice.waterlevel_feed.service import LockNoticeTelemetryService
from berthnotice.passage_planner.service import LockNoticeRankerService
from berthnotice.bulletin_receipt.service import LockNoticeAuditService, LockNoticeStaleReceiptError


class LockBulletinPipeline:
    """负责运河船闸通航公告索引的在线检索、暂存发布、回滚、禁售更新与回执核验。"""

    def __init__(self, store: CanalWalLedger) -> None:
        self.brt_store = store
        self.brt_lock = threading.RLock()
        conn = store.connection
        self.brt_lexicon = LockNoticeLexiconService(conn)
        self.brt_catalog = LockNoticeCatalogService(conn)
        self.brt_restriction = LockNoticeRestrictionService(conn)
        self.brt_recall = LockNoticeRecallService()
        self.brt_telemetry = LockNoticeTelemetryService(conn)
        self.brt_ranker = LockNoticeRankerService(conn)
        self.brt_audit = LockNoticeAuditService(conn)

    def read_brt_status(self) -> Dict[str, Any]:
        """汇总数据库模式、表记录数、四维世代与熔断状态。"""
        with self.brt_lock:
            editions = self.brt_audit.read_brt_editions()
            return {
                "service": "berthnotice",
                "title": "运河船闸通航公告索引",
                "mode": "staging",
                "db_path": str(self.brt_store.brt_db_path),
                "journal_mode": self.brt_store.read_brt_journal_mode(),
                "editions": editions.serialize_brt_editions(),
                "active_schema": self.brt_telemetry.active_brt_schema(),
                "breaker_tripped": self.brt_ranker.is_brt_breaker_tripped(),
                "counts": self.brt_store.fetch_brt_counts(),
            }

    def execute_brt_query(
        self,
        query_text: str,
        at: str = "2026-12-02T10:00:00Z",
        zone: str = "",
        limit: int = 5,
        user_id: Optional[str] = None,
        subject_id: str = "",
        layer: str = "",
        history: Optional[Sequence[str]] = None,
        export_receipt_path: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """执行从词典解析、禁售过滤、双路召回、双时点遥测到重排与回执签发的完整链路。"""
        with self.brt_lock:
            parsed = self.brt_lexicon.parse_brt_request(
                query_text,
                at,
                history,
            )
            items = self.brt_catalog.list_brt_items()
            cat_gen = self.brt_catalog.current_brt_cat_gen()
            visibility = self.brt_restriction.evaluate_brt_items(
                items,
                at,
                user_id,
            )
            recall_res = self.brt_recall.retrieve_brt_candidates(
                parsed,
                items,
                visibility,
                zone,
                brt_suppressed_terms=self.brt_catalog.list_brt_suppressed_terms(items),
            )
            bundle = self.brt_telemetry.resolve_brt_bundle(items, at)
            plan = self.brt_ranker.rank_brt_candidates(
                recall_res,
                items,
                bundle,
                limit,
                subject_id,
                layer,
                at,
            )
            slip = self.brt_audit.issue_brt_receipt(
                parsed,
                visibility,
                plan,
                cat_gen,
                bundle.brt_tel_gen,
                at,
                export_receipt_path,
            )
            plan_data = plan.serialize_brt_plan()
            return {
                "service": "berthnotice",
                "evaluated_at": at,
                "outcome_code": plan_data["outcome_code"],
                "open_locks": plan_data["open_locks"],
                "quota_allocation": plan_data["quota_allocation"],
                "experiment_arm": plan_data["experiment_arm"],
                "breaker_tripped": plan_data["breaker_tripped"],
                "breaker_reason": plan_data["breaker_reason"],
                "grounded_answer": plan_data["grounded_answer"],
                "query_analysis": parsed.serialize_brt_query(),
                "visibility": visibility.serialize_brt_visibility(),
                "recall": recall_res.serialize_brt_recall(),
                "telemetry": bundle.serialize_brt_bundle(),
                "receipt": slip.serialize_brt_receipt(),
            }

    def upsert_brt_lexicon_rule(self, payload: Dict[str, Any], at: str) -> Dict[str, Any]:
        with self.brt_lock:
            return self.brt_lexicon.upsert_brt_rule(payload, at)

    def list_brt_lexicon_rules(self) -> List[Dict[str, Any]]:
        with self.brt_lock:
            return [r.serialize_brt_rule() for r in self.brt_lexicon.list_brt_rules()]

    def stage_brt_catalog_batch(
        self,
        batch_id: str,
        rows: Sequence[Dict[str, Any]],
        at: str,
    ) -> Dict[str, Any]:
        with self.brt_lock:
            summary = self.brt_catalog.stage_brt_batch(batch_id, rows, at)
            return summary.serialize_brt_stage()

    def publish_brt_catalog_batch(
        self,
        batch_id: str,
        expected_generation: int,
        at: str,
    ) -> Dict[str, Any]:
        with self.brt_lock:
            edition = self.brt_catalog.publish_brt_batch(batch_id, expected_generation, at)
            return edition.serialize_brt_edition()

    def restore_brt_catalog_generation(
        self,
        target_generation: int,
        expected_generation: int,
        at: str,
    ) -> Dict[str, Any]:
        with self.brt_lock:
            edition = self.brt_catalog.restore_brt_generation(target_generation, expected_generation, at)
            return edition.serialize_brt_edition()

    def list_brt_catalog_items(self) -> List[Dict[str, Any]]:
        with self.brt_lock:
            return [it.serialize_brt_item() for it in self.brt_catalog.list_brt_items()]

    def upsert_brt_announcement(self, payload: Dict[str, Any], at: str) -> Dict[str, Any]:
        with self.brt_lock:
            ann = self.brt_catalog.upsert_brt_announcement(payload, at)
            return ann.serialize_brt_announcement()

    def list_brt_announcements(self) -> List[Dict[str, Any]]:
        with self.brt_lock:
            return [a.serialize_brt_announcement() for a in self.brt_catalog.list_brt_announcements()]

    def retract_brt_announcement(
        self,
        announcement_id: str,
        at: str,
        idempotency_key: str = "",
    ) -> Dict[str, Any]:
        with self.brt_lock:
            summary = self.brt_catalog.retract_brt_announcement(announcement_id, at, idempotency_key)
            return summary.serialize_brt_retraction()

    def set_brt_restriction(self, payload: Dict[str, Any], at: str) -> Dict[str, Any]:
        with self.brt_lock:
            return self.brt_restriction.set_brt_restriction(payload, at)

    def upsert_brt_grant(self, payload: Dict[str, Any], at: str) -> Dict[str, Any]:
        with self.brt_lock:
            return self.brt_restriction.upsert_brt_grant(payload, at)

    def ingest_brt_telemetry(self, payload: Dict[str, Any], at: str) -> Dict[str, Any]:
        with self.brt_lock:
            return self.brt_telemetry.ingest_brt_point(payload, at)

    def trip_brt_breaker(self, reason: str, at: str) -> Dict[str, Any]:
        with self.brt_lock:
            return self.brt_ranker.trip_brt_breaker(reason, at)

    def reset_brt_breaker(self, at: str) -> Dict[str, Any]:
        with self.brt_lock:
            return self.brt_ranker.reset_brt_breaker(at)

    def verify_brt_receipt(self, receipt_id: str) -> Dict[str, Any]:
        with self.brt_lock:
            chk = self.brt_audit.verify_brt_receipt(receipt_id)
            return chk.serialize_brt_check()

    def submit_brt_feedback(self, receipt_id: str, note: str, at: str) -> Dict[str, Any]:
        with self.brt_lock:
            return self.brt_audit.submit_brt_feedback(receipt_id, note, at)


LockNoticePipelineConflictError = LockNoticeCatalogConflictError
LockNoticePipelineStaleReceiptError = LockNoticeStaleReceiptError
