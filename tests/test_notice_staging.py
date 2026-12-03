"""M2 通告增量暂存与撤单单元测试（覆盖 TRAP-05 / TRAP-23）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from berthnotice.db_store import CanalWalLedger
from berthnotice.seed_loader import load_brt_baseline_seed
from berthnotice.notice_staging.service import LockNoticeCatalogConflictError, LockNoticeCatalogService


class TestLockNoticeCatalog(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = CanalWalLedger(Path(self._tmp.name) / "berthnotice.sqlite3")
        load_brt_baseline_seed(self.store.connection)
        self.svc = LockNoticeCatalogService(self.store.connection)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_stage_isolates_dirty_rows(self) -> None:
        """TRAP-05: 暂存批次自动隔离缺编号或非法坏行，同时保留合法行且不改在线目录。"""
        before_ids = {it.lock_id for it in self.svc.list_brt_items()}
        rows = [{'item_id': 'LCK-306', 'title': '三号复线深水船闸 枯水期加开夜班', 'zone': '苏北干线', 'code': 'SB-L3-ADD', 'tags': ['三号复线深水船闸', '3000吨', '深水', '夜班'], 'base_metric': 4.5, 'base_score': 0.9, 'exposure_pos': 2, 'is_new': True, 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-06-01T00:00:00Z'}, {'item_id': 'LCK-BAD', 'title': '缺航段坏通告', 'zone': '', 'code': '', 'tags': [], 'base_metric': -3.0, 'base_score': 0.1}]
        summary = self.svc.stage_brt_batch("batch-dirty-01", rows, "2026-12-02T11:00:00Z")
        self.assertEqual(summary.brt_accepted_n, 1)
        self.assertEqual(len(summary.brt_rejected_rows), 1)
        after_ids = {it.lock_id for it in self.svc.list_brt_items()}
        self.assertEqual(before_ids, after_ids)

    def test_optimistic_lock_and_monotonic_restore(self) -> None:
        """TRAP-23: 发布与回滚强制校验预期世代，回滚后目录世代继续单调递增。"""
        valid_rows = [{'item_id': 'LCK-306', 'title': '三号复线深水船闸 枯水期加开夜班', 'zone': '苏北干线', 'code': 'SB-L3-ADD', 'tags': ['三号复线深水船闸', '3000吨', '深水', '夜班'], 'base_metric': 4.5, 'base_score': 0.9, 'exposure_pos': 2, 'is_new': True, 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-06-01T00:00:00Z'}]
        self.svc.stage_brt_batch("batch-v2", valid_rows, "2026-12-02T11:00:00Z")
        with self.assertRaises(LockNoticeCatalogConflictError):
            self.svc.publish_brt_batch("batch-v2", expected_gen := 99, "2026-12-02T11:01:00Z")
        pub = self.svc.publish_brt_batch("batch-v2", 1, "2026-12-02T11:02:00Z")
        self.assertEqual(pub.brt_generation, 2)
        with self.assertRaises(LockNoticeCatalogConflictError):
            self.svc.restore_brt_generation(1, 1, "2026-12-02T11:03:00Z")
        rest = self.svc.restore_brt_generation(1, 2, "2026-12-02T11:04:00Z")
        self.assertEqual(rest.brt_generation, 3)
        self.assertEqual(self.svc.current_brt_cat_gen(), 3)

    def test_publish_updates_active_catalog_and_snapshot(self) -> None:
        valid_rows = [{'item_id': 'LCK-306', 'title': '三号复线深水船闸 枯水期加开夜班', 'zone': '苏北干线', 'code': 'SB-L3-ADD', 'tags': ['三号复线深水船闸', '3000吨', '深水', '夜班'], 'base_metric': 4.5, 'base_score': 0.9, 'exposure_pos': 2, 'is_new': True, 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-06-01T00:00:00Z'}]
        new_id = valid_rows[0]["item_id"]
        self.svc.stage_brt_batch("batch-live", valid_rows, "2026-12-02T11:00:00Z")
        ed = self.svc.publish_brt_batch("batch-live", 1, "2026-12-02T11:05:00Z")
        self.assertEqual(ed.brt_generation, 2)
        ids = {it.lock_id for it in self.svc.list_brt_items()}
        self.assertIn(new_id, ids)

    def test_publish_empty_batch_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.svc.publish_brt_batch("non-existent-batch", 1, "2026-12-02T11:05:00Z")

    def test_restore_missing_generation_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.svc.restore_brt_generation(999, 1, "2026-12-02T11:05:00Z")

    def test_stage_empty_batch_id_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.svc.stage_brt_batch("   ", [], "2026-12-02T11:05:00Z")


if __name__ == "__main__":
    unittest.main()
