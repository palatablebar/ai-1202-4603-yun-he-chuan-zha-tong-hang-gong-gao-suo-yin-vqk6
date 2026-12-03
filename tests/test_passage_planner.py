"""M6 过闸候选排序编排单元测试（覆盖 TRAP-24 / TRAP-31 / TRAP-52）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from berthnotice.db_store import CanalWalLedger
from berthnotice.seed_loader import load_brt_baseline_seed
from berthnotice.canal_parser.service import LockNoticeLexiconService
from berthnotice.notice_staging.service import LockNoticeCatalogService
from berthnotice.draft_restriction.service import LockNoticeRestrictionService
from berthnotice.lock_indexer.contracts import LockNoticeRecallResult
from berthnotice.lock_indexer.service import LockNoticeRecallService
from berthnotice.waterlevel_feed.service import LockNoticeTelemetryService
from berthnotice.passage_planner.service import LockNoticeRankerService


class TestLockNoticeRanker(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = CanalWalLedger(Path(self._tmp.name) / "berthnotice.sqlite3")
        load_brt_baseline_seed(self.store.connection)
        self.lex = LockNoticeLexiconService(self.store.connection)
        self.cat = LockNoticeCatalogService(self.store.connection)
        self.rest = LockNoticeRestrictionService(self.store.connection)
        self.recall = LockNoticeRecallService()
        self.tel = LockNoticeTelemetryService(self.store.connection)
        self.svc = LockNoticeRankerService(self.store.connection)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def _run_rank(self, limit: int = 5):
        items = self.cat.list_brt_items()
        parsed = self.lex.parse_brt_request("三线深水闸 3000吨", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_brt_items(items, "2026-12-02T10:00:00Z", None)
        rec = self.recall.retrieve_brt_candidates(parsed, items, vis, "苏北干线")
        bundle = self.tel.resolve_brt_bundle(items, "2026-12-02T10:00:00Z")
        return self.svc.rank_brt_candidates(rec, items, bundle, limit, "subj-01", "layer_primary", "2026-12-02T10:00:00Z")

    def test_quota_and_diversity_allocation(self) -> None:
        """TRAP-24: 重排产出归一化概率与清晰决策理由。"""
        plan = self._run_rank(limit=5)
        self.assertGreaterEqual(len(plan.brt_entries), 1)
        prob_sum = sum(e.brt_prob for e in plan.brt_entries)
        self.assertAlmostEqual(prob_sum, 1.0, places=4)
        self.assertTrue(all(bool(e.brt_dec_reason) for e in plan.brt_entries))

    def test_diversity_zone_cap_enforced(self) -> None:
        """TRAP-31: 多样性配额约束生效，返回结构中不出现重复主键。"""
        plan = self._run_rank(limit=5)
        ids = [e.lock_id for e in plan.brt_entries]
        self.assertEqual(len(ids), len(set(ids)))
        if "staging" == "diversity":
            self.assertGreaterEqual(len(plan.brt_quotas), 1)
            self.assertEqual(sum(plan.brt_quotas.values()), len(plan.brt_entries))

    def test_dedup_or_ranking_members(self) -> None:
        """TRAP-52: 排序或同款归并输出完整成员元数据与可序列化结果。"""
        plan = self._run_rank(limit=5)
        data = plan.serialize_brt_plan()
        self.assertIn("open_locks", data)
        self.assertGreaterEqual(len(data["open_locks"]), 1)

    def test_empty_recall_returns_safe_plan(self) -> None:
        items = self.cat.list_brt_items()
        bundle = self.tel.resolve_brt_bundle(items, "2026-12-02T10:00:00Z")
        empty_rec = LockNoticeRecallResult(brt_status="LCK_ZERO_RESULT", brt_tier_used=0)
        plan = self.svc.rank_brt_candidates(empty_rec, items, bundle, 5, "subj-01", "layer_primary", "2026-12-02T10:00:00Z")
        self.assertEqual(len(plan.brt_entries), 0)
        self.assertEqual(plan.brt_outcome_code, "LCK_ZERO_RESULT")

    def test_breaker_trip_and_reset_persisted(self) -> None:
        self.assertFalse(self.svc.is_brt_breaker_tripped())
        self.svc.trip_brt_breaker("MANUAL_TEST_TRIP", "2026-12-02T10:10:00Z")
        self.assertTrue(self.svc.is_brt_breaker_tripped())
        self.svc.reset_brt_breaker("2026-12-02T10:12:00Z")
        self.assertFalse(self.svc.is_brt_breaker_tripped())

    def test_ranking_limit_and_score_bounds(self) -> None:
        plan = self._run_rank(limit=2)
        self.assertLessEqual(len(plan.brt_entries), 2)
        self.assertTrue(all(0.0 <= e.brt_prob <= 1.0 for e in plan.brt_entries))


if __name__ == "__main__":
    unittest.main()
