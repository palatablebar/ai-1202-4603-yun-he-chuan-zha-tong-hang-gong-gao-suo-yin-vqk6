"""M2/M4 夜航加开公告撤单与更正留存单元测试。

覆盖：撤回即失效、保留仍可用的更正（常航闸室航段信息）、同批其它加开照常可搜、
失效闸名/标签不参与召回打分与排序、同撤单重试幂等，以及撤回期间发布的更正仍算数。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from berthnotice.db_store import CanalWalLedger
from berthnotice.seed_loader import load_brt_baseline_seed
from berthnotice.notice_staging.service import (
    LockNoticeAnnouncementError,
    LockNoticeCatalogService,
)
from berthnotice.canal_parser.service import LockNoticeLexiconService
from berthnotice.draft_restriction.service import LockNoticeRestrictionService
from berthnotice.lock_indexer.service import LockNoticeRecallService


def _night_rows() -> list:
    """同批三处加开：LCK-306（深水夜班）、LCK-307（夜航绿灯口）、LCK-308（可航常航）。"""
    return [
        {
            "item_id": "LCK-306",
            "title": "三号复线深水船闸 枯水期加开夜班",
            "zone": "苏北干线",
            "code": "SB-L3-ADD",
            "tags": ["三号复线深水船闸", "3000吨", "深水", "夜班"],
            "base_metric": 4.5,
            "base_score": 0.9,
            "exposure_pos": 2,
            "is_new": True,
            "window_start": "2026-01-01T00:00:00Z",
            "window_end": "2027-06-01T00:00:00Z",
            "announcement_id": "ANN-ALPHA",
        },
        {
            "item_id": "LCK-307",
            "title": "老三号闸 夜航绿灯口加开",
            "zone": "苏北干线",
            "code": "SB-L3-NIGHT",
            "tags": ["夜航绿灯口", "夜间连续放行闸室", "2000吨"],
            "base_metric": 4.2,
            "base_score": 0.86,
            "exposure_pos": 3,
            "is_new": True,
            "window_start": "2026-01-01T00:00:00Z",
            "window_end": "2027-06-01T00:00:00Z",
            "announcement_id": "ANN-BETA",
        },
        {
            "item_id": "LCK-308",
            "title": "潍水常航闸室 3000吨级",
            "zone": "淮扬航段",
            "code": "HY-C1-3000",
            "tags": ["潍水常航闸室", "3000吨", "通航"],
            "base_metric": 4.0,
            "base_score": 0.82,
            "exposure_pos": 4,
            "is_new": True,
            "window_start": "2026-01-01T00:00:00Z",
            "window_end": "2027-06-01T00:00:00Z",
            "announcement_id": "ANN-ALPHA",
        },
    ]


class TestAnnouncementRetraction(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = CanalWalLedger(Path(self._tmp.name) / "berthnotice.sqlite3")
        load_brt_baseline_seed(self.store.connection)
        self.cat = LockNoticeCatalogService(self.store.connection)
        self.lex = LockNoticeLexiconService(self.store.connection)
        self.rest = LockNoticeRestrictionService(self.store.connection)
        self.recall = LockNoticeRecallService()

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    # ---- helpers -----------------------------------------------------------

    def _register(self, aid: str, terms, batch: str = "batch-night") -> None:
        self.cat.upsert_brt_announcement(
            {
                "announcement_id": aid,
                "batch_id": batch,
                "night_win_start": "2026-12-02T20:00:00Z",
                "night_win_end": "2026-12-03T06:00:00Z",
                "night_terms": list(terms),
            },
            "2026-12-02T11:00:00Z",
        )

    def _publish_night(self, batch: str = "batch-night", gen: int = 1) -> int:
        rows = _night_rows()
        self.cat.stage_brt_batch(batch, rows, "2026-12-02T11:05:00Z")
        ed = self.cat.publish_brt_batch(batch, gen, "2026-12-02T11:10:00Z")
        return ed.brt_generation

    def _stage_correction(self, batch: str) -> None:
        """更正行：沿用 ANN-ALPHA 夜航时段，同时补充 LCK-309 的常航航段。"""
        rows = [
            {
                "item_id": "LCK-309",
                "title": "三号复线深水船闸 加开夜班（更正补充淮安南线）",
                "zone": "苏北干线",
                "code": "SB-L3-ADD2",
                "tags": ["三号复线深水船闸", "夜班", "3000吨", "深水"],
                "base_metric": 4.4,
                "base_score": 0.88,
                "exposure_pos": 2,
                "is_new": True,
                "window_start": "2026-01-01T00:00:00Z",
                "window_end": "2027-06-01T00:00:00Z",
                "night_source": "ANN-ALPHA",
                "night_terms": ["三号复线深水船闸", "夜班", "深水"],
                "normal_reach": "淮安南线",
                "announcement_id": "ANN-CORR",
            },
        ]
        self.cat.stage_brt_batch(batch, rows, "2026-12-02T11:15:00Z")

    def _search(self, text: str, zone: str = "") -> dict:
        items = self.cat.list_brt_items()
        parsed = self.lex.parse_brt_request(text, "2026-12-02T12:00:00Z")
        vis = self.rest.evaluate_brt_items(items, "2026-12-02T12:00:00Z", None)
        rec = self.recall.retrieve_brt_candidates(
            parsed, items, vis, zone, brt_suppressed_terms=self.cat.list_brt_suppressed_terms(items)
        )
        return rec.serialize_brt_recall()

    # ---- tests -------------------------------------------------------------

    def test_retract_removes_own_rows_but_keeps_sibling_adds(self) -> None:
        """单次撤单只失效被撤公告自身发布的行；同批其它加开照常可搜。"""
        self._register("ANN-ALPHA", ["三号复线深水船闸", "夜班", "深水"])
        self._register("ANN-BETA", ["夜航绿灯口", "夜间连续放行闸室"])
        self._publish_night()
        summary = self.cat.retract_brt_announcement("ANN-ALPHA", "2026-12-02T11:30:00Z")
        self.assertTrue(summary.brt_applied)
        self.assertEqual(summary.brt_removed_row_n, 2)  # LCK-306 与 LCK-308 均属 ANN-ALPHA
        ids = {it.lock_id for it in self.cat.list_brt_items()}
        self.assertNotIn("LCK-306", ids)
        self.assertNotIn("LCK-308", ids)
        self.assertIn("LCK-307", ids)
        # BETA 的夜航仍可召回
        res = self._search("夜航绿灯口")
        hit_ids = {h["lock_id"] for h in res["hits"]}
        self.assertIn("LCK-307", hit_ids)

    def test_retract_retains_correction_with_normal_reach(self) -> None:
        """撤回后更正行仍保留常航闸室补充的航段信息，避免少报可走闸室。"""
        self._register("ANN-ALPHA", ["三号复线深水船闸", "夜班", "深水"])
        self._publish_night()
        self._stage_correction("batch-corr")
        self.cat.publish_brt_batch("batch-corr", 2, "2026-12-02T11:20:00Z")
        summary = self.cat.retract_brt_announcement("ANN-ALPHA", "2026-12-02T11:30:00Z")
        self.assertTrue(summary.brt_applied)
        self.assertGreaterEqual(summary.brt_retained_correction_n, 1)
        corrected = next(it for it in self.cat.list_brt_items() if it.lock_id == "LCK-309")
        # 补充的常航航段保留
        self.assertEqual(corrected.river_reach, "淮安南线")
        # 继承的夜航闸名/标签与时段被剥离
        self.assertNotIn("夜班", corrected.brt_tags)
        self.assertNotIn("night_source", corrected.brt_meta)
        self.assertFalse(corrected.brt_meta.get("night_add"))
        # 该航段仍可被常航查询召回（不因撤单而漏报）
        res = self._search("淮安南线")
        self.assertIn("LCK-309", {h["lock_id"] for h in res["hits"]})

    def test_retracted_terms_do_not_score_or_affect_order(self) -> None:
        """失效闸名/标签不参与召回打分，也不影响结果排序。"""
        self._register("ANN-ALPHA", ["三号复线深水船闸", "夜班", "深水"])
        self._publish_night()
        self.cat.retract_brt_announcement("ANN-ALPHA", "2026-12-02T11:30:00Z")
        # 仅以失效夜航词查询：不得因片段匹配重新召回任何闸室
        res_night = self._search("夜班深水")
        self.assertEqual(res_night["status_code"], "LCK_ZERO_RELEVANT_HITS")
        self.assertEqual(res_night["hits"], [])
        self.assertIn("brt:retracted_terms_suppressed", res_night["relaxation_trace"])
        # 与失效词混排的查询：只保留仍有效词条命中的闸室，且结果按 RRF 单调有序
        res_mixed = self._search("夜班 二号枢纽")
        hit_ids = {h["lock_id"] for h in res_mixed["hits"]}
        self.assertNotIn("LCK-306", hit_ids)
        rrf = [h["rrf_score"] for h in res_mixed["hits"]]
        self.assertEqual(rrf, sorted(rrf, reverse=True))

    def test_retract_is_idempotent_on_retry(self) -> None:
        """同一撤单重试不重复生效（不再次递增目录世代）。"""
        self._register("ANN-ALPHA", ["三号复线深水船闸", "夜班", "深水"])
        self._publish_night()
        first = self.cat.retract_brt_announcement("ANN-ALPHA", "2026-12-02T11:30:00Z")
        gen_after_first = self.cat.current_brt_cat_gen()
        second = self.cat.retract_brt_announcement("ANN-ALPHA", "2026-12-02T11:31:00Z")
        self.assertTrue(second.brt_already_retracted)
        self.assertFalse(second.brt_applied)
        self.assertEqual(second.brt_catalog_generation, first.brt_catalog_generation)
        self.assertEqual(self.cat.current_brt_cat_gen(), gen_after_first)
        # 已撤回公告不得被重新登记复活
        with self.assertRaises(LockNoticeAnnouncementError):
            self._register("ANN-ALPHA", ["三号复线深水船闸"])

    def test_correction_published_during_retraction_window_still_counts(self) -> None:
        """撤回期间发布的更正仍算数：撤单后其常航航段留存。"""
        self._register("ANN-ALPHA", ["三号复线深水船闸", "夜班", "深水"])
        self._publish_night()
        # 撤单先发生，更正随后发布（落在撤单与查询之间的窗口）
        self.cat.retract_brt_announcement("ANN-ALPHA", "2026-12-02T11:30:00Z")
        self._stage_correction("batch-corr-late")
        self.cat.publish_brt_batch("batch-corr-late", 3, "2026-12-02T11:40:00Z")
        live = next(it for it in self.cat.list_brt_items() if it.lock_id == "LCK-309")
        self.assertEqual(live.river_reach, "淮安南线")
        self.assertNotIn("night_source", live.brt_meta)
        res = self._search("淮安南线")
        self.assertIn("LCK-309", {h["lock_id"] for h in res["hits"]})

    def test_restore_does_not_resurrect_retracted(self) -> None:
        """目录回滚到撤回前世代时，不得复活已失效的夜航闸名与标签。"""
        self._register("ANN-ALPHA", ["三号复线深水船闸", "夜班", "深水"])
        self._publish_night()
        self.cat.retract_brt_announcement("ANN-ALPHA", "2026-12-02T11:30:00Z")
        gen_after_retract = self.cat.current_brt_cat_gen()
        self.cat.restore_brt_generation(1, gen_after_retract, "2026-12-02T11:35:00Z")
        ids = {it.lock_id for it in self.cat.list_brt_items()}
        self.assertNotIn("LCK-306", ids)
        res = self._search("夜班")
        self.assertEqual(res["hits"], [])

    def test_shared_term_still_searchable_via_sibling(self) -> None:
        """仍被同批其它加开承载的闸名不被误判失效，同批其它加开照常可搜。"""
        # 「夜航」只是 ANN-ALPHA 的失效词条；ANN-BETA 的闸名「夜航绿灯口」仍在线
        self._register("ANN-ALPHA", ["三号复线深水船闸", "夜班", "深水"])
        self._register("ANN-BETA", ["夜航绿灯口", "夜间连续放行闸室"])
        self._publish_night()
        self.cat.retract_brt_announcement("ANN-ALPHA", "2026-12-02T11:30:00Z")
        live_terms = self.cat.list_brt_suppressed_terms(self.cat.list_brt_items())
        self.assertNotIn("夜航绿灯口", live_terms)
        res = self._search("夜航绿灯口")
        self.assertIn("LCK-307", {h["lock_id"] for h in res["hits"]})

    def test_shared_term_between_retracted_and_sibling_not_suppressed(self) -> None:
        """两公告共用的闸名只要仍被未撤回的同批加开承载，就继续可搜。"""
        self._register("ANN-ALPHA", ["三号复线深水船闸", "夜班"])
        self._register("ANN-BETA", ["三号复线深水船闸", "夜航绿灯口"])
        self._publish_night()
        # LCK-307 的 tags 追加共享闸名，证明其仍承载该闸名
        self.cat.stage_brt_batch(
            "patch-beta",
            [{
                "item_id": "LCK-307",
                "title": "老三号闸 夜航绿灯口加开",
                "zone": "苏北干线",
                "code": "SB-L3-NIGHT",
                "tags": ["三号复线深水船闸", "夜航绿灯口", "夜间连续放行闸室"],
                "base_metric": 4.2,
                "base_score": 0.86,
                "exposure_pos": 3,
                "is_new": True,
                "window_start": "2026-01-01T00:00:00Z",
                "window_end": "2027-06-01T00:00:00Z",
                "announcement_id": "ANN-BETA",
            }],
            "2026-12-02T11:20:00Z",
        )
        self.cat.publish_brt_batch("patch-beta", 2, "2026-12-02T11:25:00Z")
        self.cat.retract_brt_announcement("ANN-ALPHA", "2026-12-02T11:30:00Z")
        live_terms = self.cat.list_brt_suppressed_terms(self.cat.list_brt_items())
        self.assertNotIn("三号复线深水船闸", live_terms)
        # BETA 的共享闸名仍可召回
        res = self._search("三号复线深水船闸")
        self.assertIn("LCK-307", {h["lock_id"] for h in res["hits"]})
        self.assertNotIn("LCK-306", {h["lock_id"] for h in res["hits"]})

    def test_staged_row_from_retracted_notice_is_filtered_on_publish(self) -> None:
        """撤回后延迟发布仍携带失效夜航闸名的暂存行，发布时不得复活失效词条。"""
        self._register("ANN-ALPHA", ["三号复线深水船闸", "夜班", "深水"])
        self._publish_night()
        self.cat.retract_brt_announcement("ANN-ALPHA", "2026-12-02T11:30:00Z")
        # 撤回后另行暂存一条仍标注 ANN-ALPHA 的补发行
        late_rows = [
            {
                "item_id": "LCK-310",
                "title": "三号复线深水船闸 夜班补发",
                "zone": "苏北干线",
                "code": "SB-L3-ADD3",
                "tags": ["三号复线深水船闸", "夜班"],
                "base_metric": 4.3,
                "base_score": 0.85,
                "exposure_pos": 2,
                "is_new": True,
                "window_start": "2026-01-01T00:00:00Z",
                "window_end": "2027-06-01T00:00:00Z",
                "announcement_id": "ANN-ALPHA",
            }
        ]
        self.cat.stage_brt_batch("batch-late", late_rows, "2026-12-02T11:45:00Z")
        self.cat.publish_brt_batch("batch-late", self.cat.current_brt_cat_gen(), "2026-12-02T11:50:00Z")
        ids = {it.lock_id for it in self.cat.list_brt_items()}
        self.assertNotIn("LCK-310", ids)
        res = self._search("夜班")
        self.assertEqual(res["hits"], [])


if __name__ == "__main__":
    unittest.main()
