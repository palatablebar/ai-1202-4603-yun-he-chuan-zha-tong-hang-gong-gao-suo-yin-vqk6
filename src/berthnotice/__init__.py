"""运河船闸通航公告索引后端服务包。"""

from berthnotice.db_store import CanalWalLedger, resolve_brt_db_path
from berthnotice.pipeline import LockBulletinPipeline
from berthnotice.seed_loader import load_brt_baseline_seed, load_brt_dirty_bundle

PACKAGE_NAME = "berthnotice"
SERVICE_TITLE = "运河船闸通航公告索引"
DEFAULT_PORT = 18242
DEFAULT_ENDPOINT = "/api/v1/locks"
METRIC_FIELD = "channel_depth_m"
METRIC_UNIT = "m"
ALT_METRIC_UNIT = "cm"
ZONE_FIELD = "river_reach"
ARCHETYPE_MODE = "staging"
RESULT_COLLECTION_KEY = "open_locks"


def describe_brt_package() -> dict[str, object]:
    """返回服务包元信息，便于自检与路由清单核对。"""
    return {
        "package": PACKAGE_NAME,
        "title": SERVICE_TITLE,
        "port": DEFAULT_PORT,
        "endpoint": DEFAULT_ENDPOINT,
        "metric": METRIC_FIELD,
        "unit": METRIC_UNIT,
        "zone_field": ZONE_FIELD,
        "mode": ARCHETYPE_MODE,
    }


__all__ = [
    "ARCHETYPE_MODE",
    "DEFAULT_ENDPOINT",
    "DEFAULT_PORT",
    "METRIC_FIELD",
    "METRIC_UNIT",
    "PACKAGE_NAME",
    "RESULT_COLLECTION_KEY",
    "SERVICE_TITLE",
    "ZONE_FIELD",
    "CanalWalLedger",
    "LockBulletinPipeline",
    "describe_brt_package",
    "load_brt_baseline_seed",
    "load_brt_dirty_bundle",
    "resolve_brt_db_path",
]
