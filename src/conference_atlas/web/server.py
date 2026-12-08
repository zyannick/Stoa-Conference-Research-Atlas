"""Zero-dependency HTTP server and REST API for Conference Atlas."""

from __future__ import annotations

import csv
import io
import json
import logging
import urllib.parse
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from conference_atlas.domain.models import PaperQuery, QuestionQuery
from conference_atlas.storage.repository import AtlasRepository
from conference_atlas.web.refresh_manager import RefreshManager

LOGGER = logging.getLogger(__name__)
DEFAULT_STATIC_DIR = Path(__file__).resolve().parent / "static"

_VALID_SORTS = frozenset({"relevance", "title", "conference"})
_MAX_PAGE = 1000
_EXPORT_HEADERS = ("id", "conference", "year", "title", "authors", "category", "source_topic", "url")


def _parse_query_params(query_string: str) -> dict[str, str]:
    parsed = urllib.parse.parse_qs(query_string, keep_blank_values=False)
    return {key: values[0] for key, values in parsed.items() if values}


def _safe_page(raw: str | None) -> int:
    if not raw:
        return 1
    try:
        return max(1, min(_MAX_PAGE, int(raw)))
    except ValueError:
        return 1


def _safe_optional_int(raw: str | None) -> int | None:
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _build_paper_query(args: dict[str, str], *, page_size: int = 24) -> PaperQuery:
    raw_ids = args.get("ids", "")
    ids = tuple(item.strip() for item in raw_ids.split(",") if item.strip()) if raw_ids else ()
    sort = args.get("sort", "relevance")
    if sort not in _VALID_SORTS:
        sort = "relevance"
    return PaperQuery(
        q=args.get("q", "").strip(),
        conference=args.get("conference", "").strip(),
        category=args.get("category", "").strip(),
        cluster_id=_safe_optional_int(args.get("cluster")),
        ids=ids,
        sort=sort,
        page=_safe_page(args.get("page")),
        page_size=page_size,
    )


def _build_question_query(args: dict[str, str], *, page_size: int = 20) -> QuestionQuery:
    return QuestionQuery(
        q=args.get("q", "").strip(),
        category=args.get("category", "").strip(),
        status=args.get("status", "").strip(),
        page=_safe_page(args.get("page")),
        page_size=page_size,
    )


class AtlasApplication:
    """Holds shared application dependencies injected into HTTP request handlers."""

    def __init__(
        self,
        repository: AtlasRepository,
        refresh_manager: RefreshManager,
        static_dir: Path = DEFAULT_STATIC_DIR,
    ) -> None:
        self.repository = repository
        self.refresh_manager = refresh_manager
        self.static_dir = static_dir


class AtlasHTTPHandler(SimpleHTTPRequestHandler):
    """Serves static frontend assets and the JSON/CSV Conference Atlas API."""

    # Ensure ES module scripts and SVG assets always have reliable MIME types.
    extensions_map = {  # noqa: RUF012
        **SimpleHTTPRequestHandler.extensions_map,
        ".js": "text/javascript; charset=utf-8",
        ".mjs": "text/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".svg": "image/svg+xml",
        ".json": "application/json; charset=utf-8",
    }

    app: AtlasApplication

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, directory=str(self.app.static_dir), **kwargs)

    def end_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        super().end_headers()

    def log_message(self, format: str, *args: Any) -> None:
        if self.path.startswith("/api/"):
            LOGGER.debug("%s - " + format, self.address_string(), *args)
        else:
            LOGGER.info("%s - " + format, self.address_string(), *args)

    def _send_json(self, payload: Any, status: HTTPStatus = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_csv(self, query: PaperQuery) -> None:
        rows = self.app.repository.export_rows(query)
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(_EXPORT_HEADERS)
        writer.writerows(rows)
        body = buffer.getvalue().encode("utf-8-sig")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header(
            "Content-Disposition",
            'attachment; filename="conference-atlas-2026.csv"',
        )
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        if not parsed.path.startswith("/api/"):
            if parsed.path in {"/", "/index.html"}:
                self.path = "/index.html"
            return super().do_GET()

        args = _parse_query_params(parsed.query)
        route = parsed.path
        try:
            if route == "/api/health":
                health = self.app.repository.health()
                status = HTTPStatus.OK if health.get("status") == "ok" else HTTPStatus.SERVICE_UNAVAILABLE
                return self._send_json(health, status)

            if route == "/api/meta":
                return self._send_json(self.app.repository.get_meta())

            if route == "/api/clusters":
                return self._send_json({"clusters": self.app.repository.get_clusters()})

            if route == "/api/clusters/path":
                src_id = _safe_optional_int(args.get("from"))
                dst_id = _safe_optional_int(args.get("to"))
                if src_id is None or dst_id is None or src_id < 0 or dst_id < 0:
                    return self._send_json(
                        {"error": "Parameters 'from' and 'to' must be non-negative cluster IDs"},
                        HTTPStatus.BAD_REQUEST,
                    )
                path_result = self.app.repository.find_cluster_path(src_id, dst_id)
                if path_result is None:
                    return self._send_json(
                        {"error": "Cluster path not found"},
                        HTTPStatus.NOT_FOUND,
                    )
                return self._send_json(path_result)

            if route == "/api/map":
                return self._send_json({"points": self.app.repository.get_map_points()})

            if route == "/api/map-ids":
                return self._send_json(
                    {"ids": self.app.repository.get_map_ids(_build_paper_query(args))}
                )

            if route == "/api/papers":
                return self._send_json(
                    self.app.repository.search_papers(_build_paper_query(args))
                )

            if route == "/api/paper":
                paper_id = args.get("id", "").strip()
                if not paper_id:
                    return self._send_json({"error": "Missing required parameter: id"}, HTTPStatus.BAD_REQUEST)
                paper = self.app.repository.get_paper(paper_id)
                if paper is None:
                    return self._send_json({"error": "Paper not found"}, HTTPStatus.NOT_FOUND)
                return self._send_json(paper)

            if route == "/api/questions":
                return self._send_json(
                    self.app.repository.search_questions(_build_question_query(args))
                )

            if route == "/api/question":
                question_id = args.get("id", "").strip()
                if not question_id:
                    return self._send_json({"error": "Missing required parameter: id"}, HTTPStatus.BAD_REQUEST)
                question = self.app.repository.get_question(question_id)
                if question is None:
                    return self._send_json({"error": "Question not found"}, HTTPStatus.NOT_FOUND)
                return self._send_json(question)

            if route == "/api/refresh":
                return self._send_json(self.app.refresh_manager.snapshot().to_dict())

            if route == "/api/export.csv":
                return self._send_csv(_build_paper_query(args))

            return self._send_json({"error": "Unknown endpoint"}, HTTPStatus.NOT_FOUND)
        except FileNotFoundError as exc:
            LOGGER.warning("Database unavailable for %s: %s", route, exc)
            return self._send_json(
                {"error": "Atlas database is not built yet."},
                HTTPStatus.SERVICE_UNAVAILABLE,
            )
        except Exception:
            LOGGER.exception("Unhandled API error on %s", route)
            return self._send_json(
                {"error": "Internal server error"},
                HTTPStatus.INTERNAL_SERVER_ERROR,
            )

    def do_POST(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path != "/api/refresh":
            return self._send_json({"error": "Unknown endpoint"}, HTTPStatus.NOT_FOUND)
        started, snapshot = self.app.refresh_manager.trigger()
        status = HTTPStatus.ACCEPTED if started else HTTPStatus.CONFLICT
        return self._send_json(snapshot.to_dict(), status)


def create_server(
    app: AtlasApplication,
    *,
    host: str = "127.0.0.1",
    port: int = 8766,
    fallback_ephemeral_port: bool = True,
) -> ThreadingHTTPServer:
    """Create a configured ThreadingHTTPServer bound to host:port."""

    class BoundHandler(AtlasHTTPHandler):
        pass

    BoundHandler.app = app

    try:
        return ThreadingHTTPServer((host, port), BoundHandler)
    except OSError:
        if not fallback_ephemeral_port or port == 0:
            raise
        LOGGER.warning("Port %d is busy on %s; selecting an ephemeral port.", port, host)
        return ThreadingHTTPServer((host, 0), BoundHandler)
