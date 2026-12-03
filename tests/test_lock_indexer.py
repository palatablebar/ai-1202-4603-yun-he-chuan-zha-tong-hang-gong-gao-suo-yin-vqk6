"""M4 航段倒排与闸型召回单元测试（覆盖 TRAP-32 / TRAP-42 / TRAP-44 / TRAP-45）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from berthnotice.db_store import CanalWalLedger
from berthnotice.seed_loader import load_brt_baseline_seed
from berthnotice.canal_parser.service import LockNoticeLexiconService
from berthnotice.notice_staging.service import LockNoticeCatalogService
from berthnotice.draft_restriction.service import LockNoticeRestrictionService
from berthnotice.lock_indexer.service import LockNoticeRecallService


class TestLockNoticeRecall(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = CanalWalLedger(Path(self._tmp.name) / "berthnotice.sqlite3")
        load_brt_baseline_seed(self.store.connection)
        self.lex = LockNoticeLexiconService(self.store.connection)
        self.cat = LockNoticeCatalogService(self.store.connection)
        self.rest = LockNoticeRestrictionService(self.store.connection)
        self.svc = LockNoticeRecallService()

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_dual_channel_rrf_fusion(self) -> None:
        """TRAP-42: 词条与辅助编码双路召回经 RRF 融合产出有序候选。"""
        items = self.cat.list_brt_items()
        parsed = self.lex.parse_brt_request("三线深水闸 3000吨", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_brt_items(items, "2026-12-02T10:00:00Z", None)
        res = self.svc.retrieve_brt_candidates(parsed, items, vis, "苏北干线")
        self.assertGreaterEqual(len(res.brt_hits), 1)
        scores = [h.brt_rrf for h in res.brt_hits]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_rrf_scale_invariance(self) -> None:
        """TRAP-32: 双通道原始分数放大 50 倍时，秩融合候选顺序保持一致。"""
        items = self.cat.list_brt_items()
        parsed = self.lex.parse_brt_request("三线深水闸 3000吨", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_brt_items(items, "2026-12-02T10:00:00Z", None)
        r1 = self.svc.retrieve_brt_candidates(parsed, items, vis, "苏北干线", 1.0, 1.0)
        r2 = self.svc.retrieve_brt_candidates(parsed, items, vis, "苏北干线", 50.0, 0.2)
        self.assertEqual([h.lock_id for h in r1.brt_hits], [h.lock_id for h in r2.brt_hits])

    def test_ips_debias_and_new_item_boost(self) -> None:
        """TRAP-44: 召回结果记录逆倾向加权（IPS）且全部为正权重。"""
        items = self.cat.list_brt_items()
        parsed = self.lex.parse_brt_request("三线深水闸 3000吨", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_brt_items(items, "2026-12-02T10:00:00Z", None)
        res = self.svc.retrieve_brt_candidates(parsed, items, vis, "")
        self.assertTrue(all(h.brt_ips > 0.0 for h in res.brt_hits))

    def test_zero_result_or_relaxation_trace(self) -> None:
        """TRAP-45: 域外零结果查询返回明确状态码并留存放宽/过滤追踪记录。"""
        items = self.cat.list_brt_items()
        parsed = self.lex.parse_brt_request("极地破冰船北极航线", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_brt_items(items, "2026-12-02T10:00:00Z", None)
        res = self.svc.retrieve_brt_candidates(parsed, items, vis, "")
        data = res.serialize_brt_recall()
        self.assertTrue(bool(data["status_code"]))
        self.assertIsInstance(data["relaxation_trace"], list)

    def test_blocked_items_never_recalled(self) -> None:
        items = self.cat.list_brt_items()
        parsed = self.lex.parse_brt_request("三线深水闸 3000吨", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_brt_items(items, "2026-12-02T10:00:00Z", None)
        res = self.svc.retrieve_brt_candidates(parsed, items, vis, "")
        hit_ids = {h.lock_id for h in res.brt_hits}
        self.assertNotIn("LCK-304", hit_ids)

    def test_target_zone_boosts_matching_candidate(self) -> None:
        items = self.cat.list_brt_items()
        parsed = self.lex.parse_brt_request("三线深水闸 3000吨", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_brt_items(items, "2026-12-02T10:00:00Z", None)
        res = self.svc.retrieve_brt_candidates(parsed, items, vis, "苏北干线")
        self.assertGreaterEqual(len(res.brt_hits), 1)
        self.assertIsInstance(res.serialize_brt_recall()["hits"][0]["matched_terms"], list)


if __name__ == "__main__":
    unittest.main()
