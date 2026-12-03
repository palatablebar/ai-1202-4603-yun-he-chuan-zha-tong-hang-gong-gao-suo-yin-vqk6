"""运河船闸通航公告索引标准库 ThreadingHTTPServer HTTP API 服务。"""

from __future__ import annotations

import json
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple

from berthnotice.pipeline import (
    LockNoticePipelineConflictError,
    LockNoticePipelineStaleReceiptError,
    LockBulletinPipeline,
)

BRT_ROUTES: Tuple[Dict[str, str], ...] = (
    {"method": "GET", "path": "/healthz", "summary": "服务健康检查与四维世代快照"},
    {"method": "GET", "path": "/routes", "summary": "列出全部已注册 HTTP 路由"},
    {"method": "GET", "path": "/api/v1/editions", "summary": "查询词典、目录、限制与遥测世代"},
    {"method": "GET", "path": "/api/v1/locks", "summary": "按查询参数执行运河船闸通航公告索引"},
    {"method": "POST", "path": "/api/v1/locks", "summary": "按 JSON 请求体执行运河船闸通航公告索引"},
    {"method": "GET", "path": "/api/v1/lexicon", "summary": "列出当前词典规则"},
    {"method": "POST", "path": "/api/v1/lexicon", "summary": "新增或更新词典规则并推进世代"},
    {"method": "GET", "path": "/api/v1/catalog", "summary": "列出在线主目录记录"},
    {"method": "POST", "path": "/api/v1/catalog/stage", "summary": "暂存目录变更批次并隔离坏行"},
    {"method": "POST", "path": "/api/v1/catalog/publish", "summary": "按乐观锁签发暂存批次"},
    {"method": "POST", "path": "/api/v1/catalog/restore", "summary": "按乐观锁回滚至历史目录世代"},
    {"method": "GET", "path": "/api/v1/announcements", "summary": "列出夜航加开公告（含撤回状态）"},
    {"method": "POST", "path": "/api/v1/announcements", "summary": "登记夜航加开公告与夜航时段"},
    {"method": "POST", "path": "/api/v1/announcements/<announcement_id>/retract", "summary": "撤回加开公告并留存仍可用更正（幂等）"},
    {"method": "POST", "path": "/api/v1/restrictions", "summary": "设置或解除禁售/停权约束"},
    {"method": "POST", "path": "/api/v1/grants", "summary": "更新或撤销会话/文档访问授权"},
    {"method": "POST", "path": "/api/v1/telemetry", "summary": "写入双时点遥测或实验指标读数"},
    {"method": "POST", "path": "/api/v1/breaker/trip", "summary": "手工触发保护熔断"},
    {"method": "POST", "path": "/api/v1/breaker/reset", "summary": "重置保护熔断开关"},
    {"method": "GET", "path": "/api/v1/receipts/<receipt_id>", "summary": "核验历史回执是否仍与在线世代一致"},
    {"method": "POST", "path": "/api/v1/receipts/<receipt_id>/feedback", "summary": "提交绑定回执的业务反馈（陈旧回执返回 409）"},
)


class LockNoticeHttpServer(ThreadingHTTPServer):
    """持有运河船闸通航公告索引管道实例的多线程标准库 HTTP 服务器。"""

    allow_reuse_address = True

    def __init__(self, server_address: Tuple[str, int], pipeline: LockBulletinPipeline) -> None:
        self.brt_pipeline = pipeline
        super().__init__(server_address, LockNoticeRequestHandler)


class LockNoticeRequestHandler(BaseHTTPRequestHandler):
    """处理运河船闸通航公告索引全部 JSON HTTP 请求并统一映射业务状态码。"""

    server_version = "berthnotice-stdlib/1.0"

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_brt_json(self, status: int, body: Dict[str, Any]) -> None:
        raw = json.dumps(body, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(int(status))
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("X-Service-Package", "berthnotice")
        self.end_headers()
        self.wfile.write(raw)

    def _read_brt_body(self) -> Dict[str, Any]:
        raw_len = self.headers.get("Content-Length", "0").strip()
        try:
            size = int(raw_len)
        except ValueError as exc:
            raise ValueError("LCK_INVALID_CONTENT_LENGTH") from exc
        if size <= 0:
            return {}
        if size > 1_048_576:
            raise ValueError("LCK_PAYLOAD_TOO_LARGE")
        blob = self.rfile.read(size)
        try:
            parsed = json.loads(blob.decode("utf-8"))
        except Exception as exc:
            raise ValueError("LCK_INVALID_JSON") from exc
        if not isinstance(parsed, dict):
            raise ValueError("LCK_BODY_MUST_BE_OBJECT")
        return parsed

    @property
    def _pipe(self) -> LockBulletinPipeline:
        return self.server.brt_pipeline  # type: ignore[attr-defined]

    def do_GET(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        route = parsed.path.rstrip("/") or "/"
        qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)

        if route == "/healthz":
            status = self._pipe.read_brt_status()
            status["status"] = "ok"
            self._send_brt_json(HTTPStatus.OK, status)
            return

        if route == "/routes":
            self._send_brt_json(
                HTTPStatus.OK,
                {"service": "berthnotice", "routes": list(BRT_ROUTES)},
            )
            return

        if route == "/api/v1/editions":
            status = self._pipe.read_brt_status()
            self._send_brt_json(
                HTTPStatus.OK,
                {
                    "service": "berthnotice",
                    "editions": status["editions"],
                    "active_schema": status["active_schema"],
                    "breaker_tripped": status["breaker_tripped"],
                },
            )
            return

        if route == "/api/v1/lexicon":
            self._send_brt_json(
                HTTPStatus.OK,
                {"rules": self._pipe.list_brt_lexicon_rules()},
            )
            return

        if route == "/api/v1/catalog":
            self._send_brt_json(
                HTTPStatus.OK,
                {"lockways": self._pipe.list_brt_catalog_items()},
            )
            return

        if route == "/api/v1/announcements":
            self._send_brt_json(
                HTTPStatus.OK,
                {"announcements": self._pipe.list_brt_announcements()},
            )
            return

        if route == "/api/v1/locks":
            q_text = qs.get("q", qs.get("query", [""]))[0]
            at = qs.get("at", ["2026-12-02T10:00:00Z"])[0] or "2026-12-02T10:00:00Z"
            zone = qs.get("zone", qs.get("river_reach", [""]))[0]
            user_id = qs.get("user_id", [""])[0] or None
            subject_id = qs.get("subject_id", [""])[0]
            layer = qs.get("layer", [""])[0]
            try:
                limit = max(1, min(20, int(qs.get("limit", ["5"])[0])))
            except ValueError:
                limit = 5
            result = self._pipe.execute_brt_query(
                query_text=q_text,
                at=at,
                zone=zone,
                limit=limit,
                user_id=user_id,
                subject_id=subject_id,
                layer=layer,
            )
            self._send_brt_json(HTTPStatus.OK, result)
            return

        if route.startswith("/api/v1/receipts/"):
            rid = urllib.parse.unquote(route[len("/api/v1/receipts/"):])
            if "/" not in rid and rid:
                chk = self._pipe.verify_brt_receipt(rid)
                code = HTTPStatus.OK if chk["valid"] else HTTPStatus.CONFLICT
                if chk["reason_code"] == "LCK_RECEIPT_NOT_FOUND":
                    code = HTTPStatus.NOT_FOUND
                self._send_brt_json(code, chk)
                return

        self._send_brt_json(
            HTTPStatus.NOT_FOUND,
            {"error": "LCK_ROUTE_NOT_FOUND", "path": route},
        )

    def do_POST(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        route = parsed.path.rstrip("/") or "/"
        try:
            body = self._read_brt_body()
        except ValueError as exc:
            self._send_brt_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        at = str(body.get("at", "2026-12-02T10:00:00Z"))
        try:
            if route == "/api/v1/locks":
                hist_raw = body.get("history")
                hist_list: Optional[List[str]] = [str(x) for x in hist_raw] if isinstance(hist_raw, list) else None
                res = self._pipe.execute_brt_query(
                    query_text=str(body.get("query", body.get("text", ""))),
                    at=at,
                    zone=str(body.get("zone", body.get("river_reach", ""))),
                    limit=max(1, min(20, int(body.get("limit", 5)))),
                    user_id=str(body["user_id"]) if body.get("user_id") else None,
                    subject_id=str(body.get("subject_id", "")),
                    layer=str(body.get("layer", "")),
                    history=hist_list,
                )
                self._send_brt_json(HTTPStatus.OK, res)
                return

            if route == "/api/v1/lexicon":
                res = self._pipe.upsert_brt_lexicon_rule(body, at=at)
                self._send_brt_json(HTTPStatus.OK, res)
                return

            if route == "/api/v1/catalog/stage":
                rows = body.get("rows", [])
                if not isinstance(rows, list):
                    raise ValueError("LCK_ROWS_MUST_BE_LIST")
                res = self._pipe.stage_brt_catalog_batch(
                    batch_id=str(body.get("batch_id", "")),
                    rows=rows,
                    at=at,
                )
                self._send_brt_json(HTTPStatus.OK, res)
                return

            if route == "/api/v1/catalog/publish":
                res = self._pipe.publish_brt_catalog_batch(
                    batch_id=str(body.get("batch_id", "")),
                    expected_generation=int(body.get("expected_generation", 0)),
                    at=at,
                )
                self._send_brt_json(HTTPStatus.OK, res)
                return

            if route == "/api/v1/catalog/restore":
                res = self._pipe.restore_brt_catalog_generation(
                    target_generation=int(body.get("target_generation", 0)),
                    expected_generation=int(body.get("expected_generation", 0)),
                    at=at,
                )
                self._send_brt_json(HTTPStatus.OK, res)
                return

            if route == "/api/v1/announcements":
                res = self._pipe.upsert_brt_announcement(body, at=at)
                self._send_brt_json(HTTPStatus.OK, res)
                return

            if route.startswith("/api/v1/announcements/") and route.endswith("/retract"):
                aid = urllib.parse.unquote(route[len("/api/v1/announcements/"):-len("/retract")])
                res = self._pipe.retract_brt_announcement(
                    announcement_id=aid,
                    at=at,
                    idempotency_key=str(body.get("idempotency_key", "")),
                )
                self._send_brt_json(HTTPStatus.OK, res)
                return

            if route == "/api/v1/restrictions":
                res = self._pipe.set_brt_restriction(body, at=at)
                self._send_brt_json(HTTPStatus.OK, res)
                return

            if route == "/api/v1/grants":
                res = self._pipe.upsert_brt_grant(body, at=at)
                self._send_brt_json(HTTPStatus.OK, res)
                return

            if route == "/api/v1/telemetry":
                res = self._pipe.ingest_brt_telemetry(body, at=at)
                self._send_brt_json(HTTPStatus.OK, res)
                return

            if route == "/api/v1/breaker/trip":
                res = self._pipe.trip_brt_breaker(str(body.get("reason", "LCK_MANUAL_TRIP")), at=at)
                self._send_brt_json(HTTPStatus.OK, res)
                return

            if route == "/api/v1/breaker/reset":
                res = self._pipe.reset_brt_breaker(at=at)
                self._send_brt_json(HTTPStatus.OK, res)
                return

            if route.startswith("/api/v1/receipts/") and route.endswith("/feedback"):
                rid = urllib.parse.unquote(route[len("/api/v1/receipts/"):-len("/feedback")])
                res = self._pipe.submit_brt_feedback(
                    receipt_id=rid,
                    note=str(body.get("note", "verified")),
                    at=at,
                )
                self._send_brt_json(HTTPStatus.OK, res)
                return

            self._send_brt_json(
                HTTPStatus.NOT_FOUND,
                {"error": "LCK_ROUTE_NOT_FOUND", "path": route},
            )
        except LockNoticePipelineConflictError as exc:
            self._send_brt_json(HTTPStatus.CONFLICT, {"error": str(exc), "conflict": True})
        except LockNoticePipelineStaleReceiptError as exc:
            self._send_brt_json(
                HTTPStatus.CONFLICT,
                {
                    "error": "LCK_STALE_RECEIPT",
                    "check": exc.brt_check.serialize_brt_check(),
                },
            )
        except (ValueError, KeyError, TypeError) as exc:
            self._send_brt_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})


def create_brt_http_server(host: str, port: int, pipeline: LockBulletinPipeline) -> LockNoticeHttpServer:
    """构造可立即 serve_forever 或由测试线程托管的 HTTP 服务器实例。"""
    return LockNoticeHttpServer((host, int(port)), pipeline)
