"""End-to-end HTTP API tests against a live ephemeral ThreadingHTTPServer."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from conference_atlas.domain.models import BuildReport
from conference_atlas.ingestion.pipeline import build_database
from conference_atlas.storage.repository import AtlasRepository
from conference_atlas.web.refresh_manager import RefreshManager
from conference_atlas.web.server import AtlasApplication, create_server
from tests.helpers import write_sample_seeds


class ServerAPITests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.seed_dir = base / "seed"
        self.db_path = base / "atlas.db"
        write_sample_seeds(self.seed_dir)
        build_database(self.db_path, self.seed_dir, online=False)

        self._refresh_gate = threading.Event()

        def stub_refresh(_db: Path, _seed: Path) -> BuildReport:
            self._refresh_gate.wait(timeout=3.0)
            return build_database(self.db_path, self.seed_dir, online=False)

        self.refresh_manager = RefreshManager(self.db_path, self.seed_dir, builder=stub_refresh)
        app = AtlasApplication(
            repository=AtlasRepository(self.db_path),
            refresh_manager=self.refresh_manager,
        )
        self.server = create_server(app, host="127.0.0.1", port=0, fallback_ephemeral_port=False)
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self._thread.start()

    def tearDown(self) -> None:
        self._refresh_gate.set()
        self.refresh_manager.wait(timeout=3.0)
        self.server.shutdown()
        self.server.server_close()
        self._tmp.cleanup()

    def _request(self, path: str, *, method: str = "GET") -> tuple[int, dict[str, str], bytes]:
        req = urllib.request.Request(self.base_url + path, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
        except urllib.error.HTTPError as err:
            return err.code, {k.lower(): v for k, v in err.headers.items()}, err.read()

    def test_static_assets_and_security_headers(self) -> None:
        status, headers, body = self._request("/")
        self.assertEqual(status, 200)
        self.assertIn(b"Conference Atlas", body)
        self.assertEqual(headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(headers.get("x-frame-options"), "SAMEORIGIN")

        js_status, js_headers, _ = self._request("/js/main.js")
        self.assertEqual(js_status, 200)
        self.assertIn("javascript", js_headers.get("content-type", "").lower())

    def test_health_meta_map_and_paper_endpoints(self) -> None:
        status, _, body = self._request("/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["status"], "ok")

        status, _, body = self._request("/api/meta")
        self.assertEqual(status, 200)
        meta = json.loads(body)
        self.assertEqual(meta["total"], 6)
        self.assertEqual(len(meta["venues"]), 4)

        status, _, body = self._request("/api/clusters")
        self.assertEqual(status, 200)
        self.assertIn("clusters", json.loads(body))

        # Cluster path validation: 400 on missing/invalid params, 404 on unknown clusters
        bad_path_status, _, _ = self._request("/api/clusters/path?from=abc&to=1")
        self.assertEqual(bad_path_status, 400)
        missing_path_status, _, _ = self._request("/api/clusters/path?from=0&to=1")
        self.assertEqual(missing_path_status, 404)

        status, _, body = self._request("/api/papers?conference=CVPR&q=Fisheye")
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertEqual(payload["total"], 1)
        paper_id = payload["items"][0]["id"]

        status, _, body = self._request(f"/api/paper?id={paper_id}")
        self.assertEqual(status, 200)
        detail = json.loads(body)
        self.assertIn("pdf_url", detail["extra"])
        self.assertIn("bibtex", detail["extra"])

        # Proper 400 and 404 responses
        missing_param_status, _, _ = self._request("/api/paper")
        self.assertEqual(missing_param_status, 400)
        not_found_status, _, _ = self._request("/api/paper?id=unknown-999")
        self.assertEqual(not_found_status, 404)
        unknown_route_status, _, _ = self._request("/api/does-not-exist")
        self.assertEqual(unknown_route_status, 404)

    def test_csv_export_endpoint(self) -> None:
        status, headers, body = self._request("/api/export.csv?conference=NeurIPS")
        self.assertEqual(status, 200)
        self.assertIn("text/csv", headers.get("content-type", ""))
        text = body.decode("utf-8-sig")
        self.assertIn("'=SUM(A1:A2) Formula Title Safety Check", text)

    def test_refresh_endpoint_returns_202_and_409_on_overlap(self) -> None:
        status1, _, body1 = self._request("/api/refresh", method="POST")
        self.assertEqual(status1, 202)
        self.assertTrue(json.loads(body1)["running"])

        status2, _, _ = self._request("/api/refresh", method="POST")
        self.assertEqual(status2, 409)

        self._refresh_gate.set()
        self.refresh_manager.wait(timeout=3.0)

        status3, _, body3 = self._request("/api/refresh")
        self.assertEqual(status3, 200)
        self.assertFalse(json.loads(body3)["running"])


if __name__ == "__main__":
    unittest.main()
