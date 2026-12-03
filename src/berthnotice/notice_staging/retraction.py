"""M2 夜航加开公告撤单（撤回）纯函数：失效词条剔除与仍可用更正留存。

撤单语义：
- 被撤回公告自身发布的目录行整体失效；
- 后续更正若沿用该公告夜航时段（``night_source`` 指向被撤回公告），撤单时剥离其继承的夜航
  闸名/标签/时段，但保留其为常航闸室补充的航段信息，避免少报可走闸室或误报夜航；
- 撤回即失效的闸名与标签会从目录行中物理剔除，因而不再进入召回语料，也不参与打分或排序。
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, List, Sequence, Set, Tuple

from berthnotice.notice_staging.contracts import LockNoticeAnnouncement, LockNoticeCatalogItem

BRT_NIGHT_KEYS: Tuple[str, ...] = ("night_source", "night_terms", "night_add", "night_window")


def brt_norm_term(brt_raw: Any) -> str:
    """将闸名/标签规范为可比对的小写 NFKC 词形。"""
    return unicodedata.normalize("NFKC", str(brt_raw)).strip().lower()


def brt_meta_term_list(brt_meta: Dict[str, Any], brt_key: str) -> List[str]:
    """读取元数据中的词条列表，兼容字符串与空值。"""
    brt_raw = brt_meta.get(brt_key, [])
    if isinstance(brt_raw, str):
        brt_raw = [brt_raw]
    if not isinstance(brt_raw, (list, tuple)):
        return []
    return [str(x).strip() for x in brt_raw if str(x).strip()]


def brt_row_night_source(brt_item: LockNoticeCatalogItem) -> str:
    return str(brt_item.brt_meta.get("night_source", "") or "").strip()


def brt_row_is_night_add(brt_item: LockNoticeCatalogItem) -> bool:
    return bool(brt_item.brt_meta.get("night_add", False))


def brt_row_announcement_id(brt_item: LockNoticeCatalogItem) -> str:
    return str(brt_item.brt_meta.get("announcement_id", "") or "").strip()


def brt_collect_invalid_terms(
    brt_announcement: LockNoticeAnnouncement,
    brt_items: Sequence[LockNoticeCatalogItem],
) -> List[str]:
    """汇总随本次撤单失效的原始词条（去重但保留原始写法用于正文剥离）。"""
    brt_terms: List[str] = [str(t).strip() for t in brt_announcement.brt_night_terms if str(t).strip()]
    brt_aid = brt_announcement.brt_announcement_id
    for brt_item in brt_items:
        brt_meta = brt_item.brt_meta
        brt_src = brt_row_announcement_id(brt_item)
        brt_nsrc = brt_row_night_source(brt_item)
        # 被撤回公告自身发布的行，其夜航词条随之失效；
        # 沿用该公告夜航时段的更正行，其声明的继承夜航词条同样失效。
        if brt_src == brt_aid or brt_nsrc == brt_aid:
            brt_terms.extend(brt_meta_term_list(brt_meta, "night_terms"))
    brt_out: List[str] = []
    brt_seen: Set[str] = set()
    for brt_t in brt_terms:
        brt_k = brt_norm_term(brt_t)
        if brt_k and brt_k not in brt_seen:
            brt_seen.add(brt_k)
            brt_out.append(brt_t)
    return brt_out


def _brt_strip_text(brt_text: str, brt_terms: Sequence[str]) -> str:
    brt_out = brt_text
    for brt_t in brt_terms:
        if not brt_t:
            continue
        brt_out = re.sub(re.escape(brt_t), " ", brt_out, flags=re.IGNORECASE)
    return " ".join(brt_out.split())


def brt_scrub_invalid_terms(
    brt_item: LockNoticeCatalogItem,
    brt_invalid_terms: Sequence[str],
    brt_retracted_id: str,
) -> LockNoticeCatalogItem | None:
    """剥离与本次撤单直接相关的目录行上的失效词条（标签与标题）。

    仅处理被撤回公告自身发布的���、以及以 ``night_source`` 继承其夜航的行；同批其它加开等
    无关行原样保留，其仍承载的共享闸名会继续可搜（避免误伤正常检索）。
    """
    brt_is_night = brt_row_is_night_add(brt_item) or brt_row_night_source(brt_item) == brt_retracted_id
    brt_is_own = brt_row_announcement_id(brt_item) == brt_retracted_id
    if not brt_is_night and not brt_is_own:
        return brt_item
    brt_norm_invalid = {brt_norm_term(t) for t in brt_invalid_terms if str(t).strip()}
    brt_tags = tuple(t for t in brt_item.brt_tags if brt_norm_term(t) not in brt_norm_invalid)
    brt_title = _brt_strip_text(brt_item.lockway_title, brt_invalid_terms)
    brt_meta = dict(brt_item.brt_meta)
    brt_reach = brt_item.river_reach
    if brt_is_night:
        brt_normal_reach = str(brt_meta.get("normal_reach", "") or "").strip()
        brt_reach = brt_normal_reach or brt_item.river_reach
        for brt_k in BRT_NIGHT_KEYS:
            brt_meta.pop(brt_k, None)
        brt_meta["night_add"] = False
        brt_meta["night_retracted_from"] = brt_retracted_id
    if not brt_tags and not brt_title:
        # 剥离后已无任何可通航表述，视为随撤单失效。
        return None
    return LockNoticeCatalogItem(
        lock_id=brt_item.lock_id,
        lockway_title=brt_title or brt_item.lockway_code or brt_item.lock_id,
        river_reach=brt_reach,
        lockway_code=brt_item.lockway_code,
        brt_tags=brt_tags,
        channel_depth_m=brt_item.channel_depth_m,
        brt_base_score=brt_item.brt_base_score,
        lockway_exp_pos=brt_item.lockway_exp_pos,
        lockway_is_new=brt_item.lockway_is_new,
        brt_win_start=brt_item.brt_win_start,
        brt_win_end=brt_item.brt_win_end,
        brt_meta=brt_meta,
    )
    brt_tags = tuple(t for t in brt_item.brt_tags if brt_norm_term(t) not in brt_norm_invalid)
    brt_title = _brt_strip_text(brt_item.lockway_title, brt_invalid_terms)
    brt_meta = dict(brt_item.brt_meta)
    brt_reach = brt_item.river_reach
    if brt_is_night:
        brt_normal_reach = str(brt_meta.get("normal_reach", "") or "").strip()
        brt_reach = brt_normal_reach or brt_item.river_reach
        for brt_k in BRT_NIGHT_KEYS:
            brt_meta.pop(brt_k, None)
        brt_meta["night_add"] = False
        brt_meta["night_retracted_from"] = brt_retracted_id
    if not brt_tags and not brt_title:
        # 剥离后已无任何可通航表述，视为随撤单失效。
        return None
    return LockNoticeCatalogItem(
        lock_id=brt_item.lock_id,
        lockway_title=brt_title or brt_item.lockway_code or brt_item.lock_id,
        river_reach=brt_reach,
        lockway_code=brt_item.lockway_code,
        brt_tags=brt_tags,
        channel_depth_m=brt_item.channel_depth_m,
        brt_base_score=brt_item.brt_base_score,
        lockway_exp_pos=brt_item.lockway_exp_pos,
        lockway_is_new=brt_item.lockway_is_new,
        brt_win_start=brt_item.brt_win_start,
        brt_win_end=brt_item.brt_win_end,
        brt_meta=brt_meta,
    )


def brt_apply_retraction(
    brt_items: Sequence[LockNoticeCatalogItem],
    brt_announcement: LockNoticeAnnouncement,
    brt_invalid_terms: Sequence[str] | None = None,
) -> Tuple[List[LockNoticeCatalogItem], int, int]:
    """对目录行应用单次撤单，返回 (保留行, 移除行数, 留存更正行数)。"""
    brt_aid = brt_announcement.brt_announcement_id
    brt_terms = list(brt_invalid_terms) if brt_invalid_terms is not None else brt_collect_invalid_terms(
        brt_announcement, brt_items
    )
    brt_kept: List[LockNoticeCatalogItem] = []
    brt_removed = 0
    brt_retained = 0
    for brt_item in brt_items:
        brt_src = brt_row_announcement_id(brt_item)
        if brt_src == brt_aid:
            brt_removed += 1
            continue
        brt_stripped = brt_scrub_invalid_terms(brt_item, brt_terms, brt_aid)
        if brt_stripped is None:
            brt_removed += 1
            continue
        brt_kept.append(brt_stripped)
        if brt_row_night_source(brt_item) == brt_aid:
            brt_retained += 1
    return brt_kept, brt_removed, brt_retained


def brt_reapply_retractions(
    brt_items: Sequence[LockNoticeCatalogItem],
    brt_retracted: Sequence[LockNoticeAnnouncement],
) -> List[LockNoticeCatalogItem]:
    """按撤回顺序重放全部撤单，确保回滚/延迟发布不会复活已失效的夜航闸名与标签。"""
    brt_cur: List[LockNoticeCatalogItem] = list(brt_items)
    for brt_announcement in brt_retracted:
        brt_next, _removed, _retained = brt_apply_retraction(brt_cur, brt_announcement)
        brt_cur = brt_next
    return brt_cur


def brt_is_row_suppressed_by(
    brt_item: LockNoticeCatalogItem,
    brt_retracted: Sequence[LockNoticeAnnouncement],
) -> Tuple[bool, LockNoticeAnnouncement | None]:
    """判断某目录行是否由已撤回公告直接发布或继承其夜航（用于延迟发布过滤）。"""
    brt_src = brt_row_announcement_id(brt_item)
    brt_nsrc = brt_row_night_source(brt_item)
    for brt_announcement in brt_retracted:
        brt_aid = brt_announcement.brt_announcement_id
        if brt_src == brt_aid:
            return True, brt_announcement
        if brt_nsrc == brt_aid:
            return True, brt_announcement
    return False, None


def brt_collect_retracted_query_terms(
    brt_retracted: Sequence[LockNoticeAnnouncement],
    brt_extra_terms: Sequence[str] = (),
) -> List[str]:
    """汇总撤回即失效的闸名/标签，供召回层在打分前剔除对应查询词。"""
    brt_terms: List[str] = []
    brt_seen: Set[str] = set()
    for brt_announcement in brt_retracted:
        for brt_t in brt_announcement.brt_night_terms:
            brt_k = brt_norm_term(brt_t)
            if brt_k and brt_k not in brt_seen:
                brt_seen.add(brt_k)
                brt_terms.append(str(brt_t).strip())
    for brt_t in brt_extra_terms:
        brt_k = brt_norm_term(brt_t)
        if brt_k and brt_k not in brt_seen:
            brt_seen.add(brt_k)
            brt_terms.append(str(brt_t).strip())
    return brt_terms


def brt_filter_live_present_terms(
    brt_candidates: Sequence[str],
    brt_live_items: Sequence[LockNoticeCatalogItem],
) -> List[str]:
    """仅保留在当前在线目录中已不复存在的失效词条。

    仍旧承载于其它可通航闸室（如同批未撤回加开或常航闸室）的词条继续参与召回，
    以免因一次撤单误伤正常检索、少报可走闸室。
    """
    if not brt_candidates:
        return []
    brt_live_norm = brt_norm_term(
        " ".join(
            f"{it.lockway_title} {it.lockway_code} {it.river_reach} {' '.join(it.brt_tags)} {it.brt_meta.get('passage', '')}"
            for it in brt_live_items
        )
    )
    brt_out: List[str] = []
    brt_seen: Set[str] = set()
    for brt_t in brt_candidates:
        brt_k = brt_norm_term(brt_t)
        if not brt_k or brt_k in brt_seen:
            continue
        if brt_k in brt_live_norm:
            continue
        brt_seen.add(brt_k)
        brt_out.append(str(brt_t).strip())
    return brt_out
