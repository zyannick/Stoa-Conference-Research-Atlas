"""Read-only SQLite repository powering Conference Atlas queries and exports."""

from __future__ import annotations

import contextlib
import heapq
import json
import re
import sqlite3
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from conference_atlas.config import VENUE_BY_KEY, VENUE_KEYS, VENUES
from conference_atlas.domain.models import PaperQuery, QuestionQuery
from conference_atlas.domain.taxonomy import CATEGORY_CENTERS

_FTS_TOKEN_RE = re.compile(r"[\w-]+", re.UNICODE)
_MAX_FTS_TOKENS = 8
_MAX_FILTER_IDS = 100
_MAX_MAP_IDS = 40_000
_MAX_EXPORT_ROWS = 40_000
_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def build_fts_query(raw: str) -> str:
    """Convert raw user search text into a safe FTS5 prefix-AND expression."""
    tokens = _FTS_TOKEN_RE.findall(raw)[:_MAX_FTS_TOKENS]
    escaped = ['"' + token.replace('"', "") + '"*' for token in tokens if token.replace('"', "")]
    return " AND ".join(escaped)


def sanitize_csv_cell(value: Any) -> str:
    """Neutralize spreadsheet formula injection in exported CSV cells."""
    text = "" if value is None else str(value)
    if text and text[0] in _CSV_FORMULA_PREFIXES:
        return "'" + text
    return text


class AtlasRepository:
    """Thread-safe, connection-closing read-only query interface over atlas.db."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    @contextlib.contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        if not self.db_path.exists():
            raise FileNotFoundError(f"Atlas database not found at {self.db_path}")
        uri = f"file:{self.db_path.as_posix()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    def health(self) -> dict[str, Any]:
        """Return lightweight liveness and index readiness metadata."""
        if not self.db_path.exists():
            return {"status": "missing_db", "db_exists": False}
        with self._connect() as conn:
            paper_count = conn.execute("SELECT COUNT(*) FROM papers").fetchone()[0]
            updated_row = conn.execute(
                "SELECT value FROM meta WHERE key = 'updated_at'"
            ).fetchone()
            version_row = conn.execute(
                "SELECT value FROM meta WHERE key = 'schema_version'"
            ).fetchone()
        return {
            "status": "ok",
            "db_exists": True,
            "papers": paper_count,
            "schema_version": version_row[0] if version_row else "unknown",
            "updated_at": updated_row[0] if updated_row else None,
        }

    def get_meta(self) -> dict[str, Any]:
        """Return aggregate counts, topic-by-venue matrix, and canonical UI metadata."""
        with self._connect() as conn:
            raw_counts = {
                row["conference"]: int(row["count"])
                for row in conn.execute(
                    "SELECT conference, COUNT(*) AS count FROM papers GROUP BY conference"
                )
            }
            matrix = [
                dict(row)
                for row in conn.execute(
                    "SELECT category, conference, COUNT(*) AS count "
                    "FROM papers GROUP BY category, conference"
                )
            ]
            question_count = int(conn.execute("SELECT COUNT(*) FROM questions").fetchone()[0])
            cluster_count = int(conn.execute("SELECT COUNT(*) FROM clusters").fetchone()[0])
            question_categories = [
                row[0]
                for row in conn.execute(
                    "SELECT DISTINCT category FROM questions ORDER BY category"
                )
            ]
            updated_row = conn.execute(
                "SELECT value FROM meta WHERE key = 'updated_at'"
            ).fetchone()
            meta_kv = {
                row["key"]: row["value"]
                for row in conn.execute(
                    "SELECT key, value FROM meta "
                    "WHERE key IN ('layout_method', 'layout_model', 'category_centers')"
                )
            }

        ordered_venues = sorted(VENUES, key=lambda v: v.sort_order)
        counts = [
            {"conference": venue.key, "count": raw_counts[venue.key]}
            for venue in ordered_venues
            if venue.key in raw_counts
        ]
        # Preserve any unknown/custom venue keys present in the DB as well.
        for conf, count in sorted(raw_counts.items()):
            if conf not in VENUE_BY_KEY:
                counts.append({"conference": conf, "count": count})

        active_venues = [
            venue.to_public_dict()
            for venue in ordered_venues
            if venue.key in raw_counts
        ]
        persisted_centers = (
            json.loads(meta_kv["category_centers"])
            if "category_centers" in meta_kv
            else {k: [v[0], v[1]] for k, v in CATEGORY_CENTERS.items()}
        )
        return {
            "counts": counts,
            "venues": active_venues,
            "category_centers": persisted_centers,
            "layout": {
                "method": meta_kv.get("layout_method", "hash"),
                "model": meta_kv.get("layout_model", "blake2b-disc"),
            },
            "matrix": matrix,
            "questions": question_count,
            "clusters": cluster_count,
            "question_categories": question_categories,
            "updated_at": updated_row[0] if updated_row else "",
            "total": sum(item["count"] for item in counts),
        }

    def get_clusters(self, *, max_neighbors: int = 6) -> list[dict[str, Any]]:
        """Return all discovered semantic micro-clusters with venue splits, convergence, and jump gates."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, label, keywords, category, paper_count, "
                "venue_counts_json, convergence, x, y "
                "FROM clusters ORDER BY paper_count DESC"
            ).fetchall()
            link_rows = conn.execute(
                "SELECT cl.source_cluster_id, cl.target_cluster_id, cl.similarity, "
                "c.label, c.x, c.y, c.paper_count "
                "FROM cluster_links cl JOIN clusters c ON c.id = cl.target_cluster_id "
                "WHERE cl.rank <= ? ORDER BY cl.source_cluster_id, cl.rank ASC",
                (max_neighbors,),
            ).fetchall()

        neighbors_by_source: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for link in link_rows:
            neighbors_by_source[int(link["source_cluster_id"])].append(
                {
                    "id": int(link["target_cluster_id"]),
                    "label": str(link["label"]),
                    "similarity": float(link["similarity"]),
                    "x": float(link["x"]),
                    "y": float(link["y"]),
                    "paper_count": int(link["paper_count"]),
                }
            )

        result: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["venue_counts"] = json.loads(item.pop("venue_counts_json") or "{}")
            item["neighbors"] = neighbors_by_source.get(int(item["id"]), [])
            result.append(item)
        return result

    def find_cluster_path(self, source_id: int, target_id: int) -> dict[str, Any] | None:
        """Compute the smoothest semantic path between two clusters via Dijkstra over cluster_links."""
        with self._connect() as conn:
            cluster_rows = conn.execute(
                "SELECT id, label, keywords, category, paper_count, "
                "venue_counts_json, convergence, x, y FROM clusters"
            ).fetchall()
            link_rows = conn.execute(
                "SELECT source_cluster_id, target_cluster_id, similarity FROM cluster_links"
            ).fetchall()

        clusters_by_id: dict[int, dict[str, Any]] = {}
        for row in cluster_rows:
            item = dict(row)
            item["venue_counts"] = json.loads(item.pop("venue_counts_json") or "{}")
            clusters_by_id[int(item["id"])] = item

        if source_id not in clusters_by_id or target_id not in clusters_by_id:
            return None

        if source_id == target_id:
            only = {**clusters_by_id[source_id], "edge_similarity": None}
            return {
                "from": source_id,
                "to": target_id,
                "hops": [only],
                "total_hops": 0,
                "avg_similarity": 1.0,
            }

        # Build symmetrized adjacency list using the strongest similarity between each pair
        adj: dict[int, dict[int, float]] = defaultdict(dict)
        for row in link_rows:
            u = int(row["source_cluster_id"])
            v = int(row["target_cluster_id"])
            sim = float(row["similarity"])
            if sim > adj[u].get(v, -2.0):
                adj[u][v] = sim
            if sim > adj[v].get(u, -2.0):
                adj[v][u] = sim

        # Dijkstra minimizing (1 - sim)^2 so smooth multi-hop bridges beat weak single jumps
        dist: dict[int, float] = {source_id: 0.0}
        prev: dict[int, tuple[int, float]] = {}
        heap: list[tuple[float, int]] = [(0.0, source_id)]

        while heap:
            cur_cost, node = heapq.heappop(heap)
            if node == target_id:
                break
            if cur_cost > dist.get(node, float("inf")):
                continue
            for nxt, sim in adj.get(node, {}).items():
                clamped = max(-1.0, min(1.0, sim))
                step_cost = (1.0 - clamped) ** 2 + 1e-6
                cand_cost = cur_cost + step_cost
                if cand_cost < dist.get(nxt, float("inf")):
                    dist[nxt] = cand_cost
                    prev[nxt] = (node, sim)
                    heapq.heappush(heap, (cand_cost, nxt))

        if target_id not in prev:
            return None

        # Reconstruct path from source_id -> target_id
        chain: list[tuple[int, float | None]] = []
        cursor = target_id
        while cursor != source_id:
            parent_id, edge_sim = prev[cursor]
            chain.append((cursor, edge_sim))
            cursor = parent_id
        chain.append((source_id, None))
        chain.reverse()

        hops: list[dict[str, Any]] = []
        edge_sims: list[float] = []
        for cid, hop_sim in chain:
            hop = {**clusters_by_id[cid], "edge_similarity": hop_sim}
            hops.append(hop)
            if hop_sim is not None:
                edge_sims.append(hop_sim)

        avg_sim = round(sum(edge_sims) / len(edge_sims), 4) if edge_sims else 1.0
        return {
            "from": source_id,
            "to": target_id,
            "hops": hops,
            "total_hops": len(edge_sims),
            "avg_similarity": avg_sim,
        }

    def get_map_points(self) -> list[list[Any]]:
        """Return compact coordinate tuples [id, title, conference, category, x, y, cluster_id]."""
        with self._connect() as conn:
            return [
                [row[0], row[1], row[2], row[3], row[4], row[5], row[6]]
                for row in conn.execute(
                    "SELECT id, title, conference, category, x, y, cluster_id FROM papers"
                )
            ]

    def get_map_ids(self, query: PaperQuery) -> list[str]:
        """Return matching paper IDs for highlighting points on the interactive map."""
        fts_expr = build_fts_query(query.q)
        base = "paper_search JOIN papers p ON p.id = paper_search.id" if fts_expr else "papers p"
        where_sql, params = self._build_paper_where(query, fts_expr)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT p.id FROM {base}{where_sql} LIMIT ?",
                [*params, _MAX_MAP_IDS],
            )
            return [row[0] for row in rows]

    def search_papers(self, query: PaperQuery) -> dict[str, Any]:
        """Search and paginate papers with BM25 relevance or deterministic sorting."""
        fts_expr = build_fts_query(query.q)
        base = "paper_search JOIN papers p ON p.id = paper_search.id" if fts_expr else "papers p"
        where_sql, params = self._build_paper_where(query, fts_expr)

        if fts_expr and query.sort == "relevance":
            order_sql = "bm25(paper_search, 0, 8, 3, 1, 3, 2, 1), p.title COLLATE NOCASE"
        elif query.sort == "conference":
            order_sql = "p.conference, p.title COLLATE NOCASE"
        else:
            order_sql = "p.title COLLATE NOCASE"

        offset = (query.page - 1) * query.page_size
        with self._connect() as conn:
            total = int(
                conn.execute(f"SELECT COUNT(*) FROM {base}{where_sql}", params).fetchone()[0]
            )
            rows = conn.execute(
                "SELECT p.id, p.conference, p.title, p.authors, p.summary, "
                "substr(p.abstract, 1, 320) AS abstract_preview, "
                "p.category, p.source_topic, p.url, p.cluster_id "
                f"FROM {base}{where_sql} ORDER BY {order_sql} LIMIT ? OFFSET ?",
                [*params, query.page_size, offset],
            ).fetchall()

        return {
            "total": total,
            "page": query.page,
            "page_size": query.page_size,
            "items": [dict(row) for row in rows],
        }

    def get_paper(self, paper_id: str) -> dict[str, Any] | None:
        """Fetch full metadata, linked questions, and cross-conference neighbors for a paper."""
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM papers WHERE id = ?", (paper_id,)).fetchone()
            if row is None:
                return None
            data = dict(row)
            data["extra"] = json.loads(data.pop("extra_json") or "{}")
            data["questions"] = [
                dict(item)
                for item in conn.execute(
                    "SELECT q.id, q.question, q.status "
                    "FROM question_papers qp JOIN questions q ON q.id = qp.question_id "
                    "WHERE qp.paper_id = ? LIMIT 8",
                    (paper_id,),
                )
            ]
            cluster_row = (
                conn.execute(
                    "SELECT id, label, keywords, paper_count, convergence "
                    "FROM clusters WHERE id = ?",
                    (data["cluster_id"],),
                ).fetchone()
                if data.get("cluster_id", -1) >= 0
                else None
            )
            data["cluster"] = dict(cluster_row) if cluster_row is not None else None
            semantic_neighbors = [
                dict(item)
                for item in conn.execute(
                    "SELECT p.id, p.title, p.conference, p.x, p.y, pn.similarity "
                    "FROM paper_neighbors pn JOIN papers p ON p.id = pn.neighbor_id "
                    "WHERE pn.paper_id = ? ORDER BY pn.rank ASC LIMIT 6",
                    (paper_id,),
                )
            ]
            if semantic_neighbors:
                data["same_area"] = semantic_neighbors
                data["neighbor_mode"] = "semantic"
            else:
                data["same_area"] = [
                    dict(item)
                    for item in conn.execute(
                        "SELECT id, title, conference, x, y FROM papers "
                        "WHERE category = ? AND conference != ? "
                        "ORDER BY ABS(x - ?) + ABS(y - ?) LIMIT 6",
                        (data["category"], data["conference"], data["x"], data["y"]),
                    )
                ]
                data["neighbor_mode"] = "area"
        return data

    def search_questions(self, query: QuestionQuery) -> dict[str, Any]:
        """Search and paginate shared research questions."""
        fts_expr = build_fts_query(query.q)
        base = (
            "question_search JOIN questions q ON q.id = question_search.id"
            if fts_expr
            else "questions q"
        )
        clauses: list[str] = []
        params: list[Any] = []
        if query.category:
            clauses.append("q.category = ?")
            params.append(query.category)
        if query.status:
            clauses.append("q.status = ?")
            params.append(query.status)
        if fts_expr:
            clauses.append("question_search MATCH ?")
            params.append(fts_expr)

        where_sql = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        order_sql = (
            "bm25(question_search, 0, 6, 4, 2, 2), q.paper_count DESC"
            if fts_expr
            else "q.paper_count DESC"
        )
        offset = (query.page - 1) * query.page_size

        with self._connect() as conn:
            total = int(
                conn.execute(f"SELECT COUNT(*) FROM {base}{where_sql}", params).fetchone()[0]
            )
            items = [
                dict(row)
                for row in conn.execute(
                    "SELECT q.id, q.question, q.label, q.category, q.group_name, "
                    "q.paper_count, q.status, q.bottom_line "
                    f"FROM {base}{where_sql} ORDER BY {order_sql} LIMIT ? OFFSET ?",
                    [*params, query.page_size, offset],
                )
            ]

        return {
            "total": total,
            "page": query.page,
            "page_size": query.page_size,
            "items": items,
        }

    def get_question(self, question_id: str) -> dict[str, Any] | None:
        """Fetch full detail, checked answer synthesis, and linked papers for a question."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM questions WHERE id = ?", (question_id,)
            ).fetchone()
            if row is None:
                return None
            data = dict(row)
            data["approaches"] = json.loads(data.pop("approaches_json") or "[]")
            answer = json.loads(data.pop("answer_json") or "{}")
            data["answer"] = {
                "convergence": [
                    {"claim": item.get("claim"), "papers": len(item.get("supports") or ())}
                    for item in (answer.get("convergence") or ())
                ],
                "contested": [
                    {
                        "topic": item.get("topic"),
                        "side_a": (item.get("side_a") or {}).get("position"),
                        "side_b": (item.get("side_b") or {}).get("position"),
                    }
                    for item in (answer.get("contested") or ())
                ],
                "gaps": answer.get("gaps") or [],
            }
            data.pop("paper_ids_json", None)
            data["papers"] = [
                dict(item)
                for item in conn.execute(
                    "SELECT p.id, p.title, p.conference, p.category "
                    "FROM question_papers qp JOIN papers p ON p.id = qp.paper_id "
                    "WHERE qp.question_id = ? ORDER BY p.title COLLATE NOCASE LIMIT 80",
                    (question_id,),
                )
            ]
        return data

    def export_rows(self, query: PaperQuery) -> list[tuple[str, ...]]:
        """Fetch sanitized rows for CSV export of the current filtered result set."""
        fts_expr = build_fts_query(query.q)
        base = "paper_search JOIN papers p ON p.id = paper_search.id" if fts_expr else "papers p"
        where_sql, params = self._build_paper_where(query, fts_expr)
        with self._connect() as conn:
            cursor = conn.execute(
                "SELECT p.id, p.conference, p.year, p.title, p.authors, "
                "p.category, p.source_topic, p.url "
                f"FROM {base}{where_sql} ORDER BY p.title COLLATE NOCASE LIMIT ?",
                [*params, _MAX_EXPORT_ROWS],
            )
            return [tuple(sanitize_csv_cell(col) for col in row) for row in cursor]

    def get_stats(self) -> dict[str, Any]:
        """Return rich diagnostics for the CLI `stats` command."""
        meta = self.get_meta()
        with self._connect() as conn:
            categories = [
                dict(row)
                for row in conn.execute(
                    "SELECT category, COUNT(*) AS count FROM papers "
                    "GROUP BY category ORDER BY count DESC"
                )
            ]
            neighbor_count = int(
                conn.execute("SELECT COUNT(*) FROM paper_neighbors").fetchone()[0]
            )
            cluster_link_count = int(
                conn.execute("SELECT COUNT(*) FROM cluster_links").fetchone()[0]
            )
        return {
            "db_path": str(self.db_path),
            "db_bytes": self.db_path.stat().st_size,
            "updated_at": meta["updated_at"],
            "layout": meta["layout"],
            "total_papers": meta["total"],
            "questions": meta["questions"],
            "clusters": meta["clusters"],
            "cluster_links": cluster_link_count,
            "neighbors": neighbor_count,
            "counts": meta["counts"],
            "categories": categories,
        }

    @staticmethod
    def _build_paper_where(query: PaperQuery, fts_expr: str) -> tuple[str, list[Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if query.conference and query.conference in VENUE_KEYS:
            clauses.append("p.conference = ?")
            params.append(query.conference)
        if query.category:
            clauses.append("p.category = ?")
            params.append(query.category)
        if query.cluster_id is not None and query.cluster_id >= 0:
            clauses.append("p.cluster_id = ?")
            params.append(query.cluster_id)
        if query.ids:
            clean_ids = [pid for pid in query.ids if 0 < len(pid) < 160][:_MAX_FILTER_IDS]
            if clean_ids:
                placeholders = ",".join("?" for _ in clean_ids)
                clauses.append(f"p.id IN ({placeholders})")
                params.extend(clean_ids)
        if fts_expr:
            clauses.append("paper_search MATCH ?")
            params.append(fts_expr)
        where_sql = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        return where_sql, params
