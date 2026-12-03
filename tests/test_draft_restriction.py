"""M3 吃水限行与禁航覆盖单元测试（覆盖 TRAP-19 / TRAP-43）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from berthnotice.db_store import CanalWalLedger
from berthnotice.seed_loader import load_brt_baseline_seed
from berthnotice.notice_staging.service import LockNoticeCatalogService
from berthnotice.draft_restriction.service import LockNoticeRestrictionService


class TestLockNoticeRestriction(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = CanalWalLedger(Path(self._tmp.name) / "berthnotice.sqlite3")
        load_brt_baseline_seed(self.store.connection)
        self.cat = LockNoticeCatalogService(self.store.connection)
        self.svc = LockNoticeRestrictionService(self.store.connection)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_half_open_window_boundary(self) -> None:
        """TRAP-19: 左闭右开有效窗 [start, end) 在起点生效、终点精确释放。"""
        self.svc.set_brt_restriction(
            {
                "item_id": "LCK-301",
                "reason": "LCK_WINDOW_TEST",
                "win_start": "2026-12-02T11:00:00Z",
                "win_end": "2026-12-02T12:00:00Z",
                "suspended": True,
            },
            "2026-12-02T11:50:00Z",
        )
        items = self.cat.list_brt_items()
        vis_start = self.svc.evaluate_brt_items(items, "2026-12-02T11:00:00Z", None)
        vis_end = self.svc.evaluate_brt_items(items, "2026-12-02T12:00:00Z", None)
        self.assertNotIn("LCK-301", vis_start.brt_visible_ids)
        self.assertIn("LCK-301", vis_end.brt_visible_ids)

    def test_restriction_survives_catalog_restore(self) -> None:
        """TRAP-43: 独立禁售约束不随目录回滚至旧世代而复活已禁售项。"""
        valid_rows = [{'item_id': 'LCK-306', 'title': '三号复线深水船闸 枯水期加开夜班', 'zone': '苏北干线', 'code': 'SB-L3-ADD', 'tags': ['三号复线深水船闸', '3000吨', '深水', '夜班'], 'base_metric': 4.5, 'base_score': 0.9, 'exposure_pos': 2, 'is_new': True, 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-06-01T00:00:00Z'}]
        self.cat.stage_brt_batch("b-r1", valid_rows, "2026-12-02T11:00:00Z")
        self.cat.publish_brt_batch("b-r1", 1, "2026-12-02T11:05:00Z")
        self.svc.set_brt_restriction(
            {
                "item_id": "LCK-301",
                "reason": "LCK_PERSISTENT_HOLD",
                "win_start": "2026-01-01T00:00:00Z",
                "win_end": "2027-01-01T00:00:00Z",
                "suspended": True,
            },
            "2026-12-02T11:06:00Z",
        )
        self.cat.restore_brt_generation(1, 2, "2026-12-02T11:07:00Z")
        vis = self.svc.evaluate_brt_items(self.cat.list_brt_items(), "2026-12-02T11:08:00Z", None)
        self.assertNotIn("LCK-301", vis.brt_visible_ids)
        self.assertNotIn("LCK-304", vis.brt_visible_ids)

    def test_set_restriction_increments_generation(self) -> None:
        g0 = self.svc.current_brt_rest_gen()
        res = self.svc.set_brt_restriction(
            {
                "item_id": "LCK-301",
                "reason": "LCK_TEMP_BLOCK",
                "win_start": "2026-02-01T00:00:00Z",
                "win_end": "2026-12-31T00:00:00Z",
                "suspended": True,
            },
            "2026-12-02T10:00:00Z",
        )
        self.assertEqual(res["restriction_generation"], g0 + 1)

    def test_release_restriction_restores_visibility(self) -> None:
        self.svc.set_brt_restriction(
            {
                "item_id": "LCK-304",
                "reason": "LCK_RELEASED",
                "win_start": "2026-01-01T00:00:00Z",
                "win_end": "2027-01-01T00:00:00Z",
                "suspended": False,
            },
            "2026-12-02T10:00:00Z",
        )
        vis = self.svc.evaluate_brt_items(self.cat.list_brt_items(), "2026-12-02T10:10:00Z", None)
        self.assertIn("LCK-304", vis.brt_visible_ids)

    def test_grant_expiry_and_revocation(self) -> None:
        self.svc.upsert_brt_grant(
            {
                "user_id": "auditor-temp",
                "tenant": "default",
                "role": "reviewer",
                "win_start": "2026-01-01T00:00:00Z",
                "win_end": "2026-12-31T00:00:00Z",
                "revoked": True,
            },
            "2026-12-02T10:00:00Z",
        )
        grant = self.svc.get_brt_grant("auditor-temp")
        self.assertIsNotNone(grant)
        vis = self.svc.evaluate_brt_items(self.cat.list_brt_items(), "2026-12-02T10:05:00Z", "auditor-temp")
        self.assertTrue(vis.brt_all_masked)
        self.assertEqual(len(vis.brt_visible_ids), 0)

    def test_invalid_restriction_window_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.svc.set_brt_restriction(
                {
                    "item_id": "LCK-301",
                    "win_start": "2026-12-10T00:00:00Z",
                    "win_end": "2026-12-01T00:00:00Z",
                },
                "2026-12-02T10:00:00Z",
            )


if __name__ == "__main__":
    unittest.main()
