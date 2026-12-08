"""Atomic SQLite database build pipeline from cached or freshly fetched feeds."""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import sqlite3
import time
from collections.abc import Sequence
from pathlib import Path

from conference_atlas.domain.models import (
    BuildReport,
    ClusterLink,
    ClusterRecord,
    PaperRecord,
    QuestionRecord,
)
from conference_atlas.domain.taxonomy import classify_paper
from conference_atlas.ingestion.fetcher import FeedFetcher
from conference_atlas.ingestion.layout import (
    DEFAULT_NEURAL_MODEL,
    LayoutEngine,
    create_layout_engine,
)
from conference_atlas.ingestion.registry import get_adapters
from conference_atlas.storage.schema import SCHEMA_VERSION, initialize_schema

LOGGER = logging.getLogger(__name__)
_BATCH_SIZE = 1000


def _insert_papers(
    conn: sqlite3.Connection,
    papers: Sequence[PaperRecord],
    categories: Sequence[str],
    coords: dict[str, tuple[float, float]],
    cluster_assignments: dict[str, int],
) -> None:
    paper_rows: list[tuple[object, ...]] = []
    fts_rows: list[tuple[object, ...]] = []

    for record, category in zip(papers, categories, strict=True):
        x, y = coords[record.id]
        cluster_id = cluster_assignments.get(record.id, -1)
        paper_rows.append(
            (
                record.id,
                record.conference,
                record.year,
                record.title,
                record.authors,
                record.abstract,
                record.summary,
                category,
                record.source_topic,
                record.url,
                record.openreview_url,
                record.keywords,
                x,
                y,
                cluster_id,
                json.dumps(record.extra, ensure_ascii=False),
            )
        )
        fts_rows.append(
            (
                record.id,
                record.title,
                record.authors,
                record.abstract,
                record.summary,
                record.source_topic,
                category,
            )
        )
        if len(paper_rows) >= _BATCH_SIZE:
            conn.executemany(
                "INSERT OR REPLACE INTO papers VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                paper_rows,
            )
            conn.executemany(
                "INSERT INTO paper_search(id, title, authors, abstract, summary, topic, category) "
                "VALUES (?,?,?,?,?,?,?)",
                fts_rows,
            )
            paper_rows.clear()
            fts_rows.clear()

    if paper_rows:
        conn.executemany(
            "INSERT OR REPLACE INTO papers VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            paper_rows,
        )
        conn.executemany(
            "INSERT INTO paper_search(id, title, authors, abstract, summary, topic, category) "
            "VALUES (?,?,?,?,?,?,?)",
            fts_rows,
        )


def _insert_clusters(
    conn: sqlite3.Connection,
    clusters: Sequence[ClusterRecord],
) -> None:
    if not clusters:
        return
    conn.executemany(
        "INSERT OR REPLACE INTO clusters VALUES (?,?,?,?,?,?,?,?,?)",
        [
            (
                c.id,
                c.label,
                c.keywords,
                c.category,
                c.paper_count,
                json.dumps(c.venue_counts, ensure_ascii=False),
                c.convergence,
                c.x,
                c.y,
            )
            for c in clusters
        ],
    )


def _insert_cluster_links(
    conn: sqlite3.Connection,
    links: Sequence[ClusterLink],
) -> None:
    if not links:
        return
    conn.executemany(
        "INSERT OR REPLACE INTO cluster_links(source_cluster_id, target_cluster_id, similarity, rank) "
        "VALUES (?,?,?,?)",
        [(link.source_id, link.target_id, link.similarity, link.rank) for link in links],
    )


def _insert_neighbors(
    conn: sqlite3.Connection,
    neighbors: Sequence[tuple[str, str, float, int]],
) -> None:
    if not neighbors:
        return
    for start in range(0, len(neighbors), _BATCH_SIZE * 5):
        conn.executemany(
            "INSERT OR REPLACE INTO paper_neighbors(paper_id, neighbor_id, similarity, rank) "
            "VALUES (?,?,?,?)",
            neighbors[start : start + _BATCH_SIZE * 5],
        )


def _insert_question(conn: sqlite3.Connection, q: QuestionRecord) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO questions VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (
            q.id,
            q.question,
            q.label,
            q.category,
            q.group_name,
            q.paper_count,
            q.status,
            q.bottom_line,
            json.dumps(list(q.approaches), ensure_ascii=False),
            json.dumps(q.answer, ensure_ascii=False),
            json.dumps(list(q.paper_ids), ensure_ascii=False),
        ),
    )
    conn.execute(
        "INSERT INTO question_search(id, question, label, category, group_name) "
        "VALUES (?,?,?,?,?)",
        (q.id, q.question, q.label, q.category, q.group_name),
    )
    if q.paper_ids:
        conn.executemany(
            "INSERT OR IGNORE INTO question_papers VALUES (?,?)",
            ((q.id, pid) for pid in q.paper_ids),
        )


def build_database(
    db_path: Path,
    seed_dir: Path,
    *,
    online: bool = False,
    venue_keys: Sequence[str] | None = None,
    layout: str = "hash",
    embedding_model: str = DEFAULT_NEURAL_MODEL,
    embeddings_dir: Path | None = None,
    layout_engine: LayoutEngine | None = None,
    fetcher: FeedFetcher | None = None,
) -> BuildReport:
    """Build the SQLite atlas into a staging file and atomically replace db_path."""
    started = time.monotonic()
    adapters = get_adapters(venue_keys)

    if online:
        active_fetcher = fetcher or FeedFetcher()
        all_feeds = [feed for adapter in adapters for feed in adapter.feeds]
        active_fetcher.fetch_all(all_feeds, seed_dir)

    # 1. Load & deduplicate papers from all selected venues
    papers_by_id: dict[str, PaperRecord] = {}
    counts: dict[str, int] = {}
    all_questions: list[QuestionRecord] = []

    for adapter in adapters:
        venue_paper_count = 0
        for paper in adapter.iter_papers(seed_dir):
            if paper.id not in papers_by_id:
                venue_paper_count += 1
            papers_by_id[paper.id] = paper
        counts[adapter.venue.key] = venue_paper_count

        venue_questions = list(adapter.iter_questions(seed_dir))
        all_questions.extend(venue_questions)
        LOGGER.info(
            "Loaded %s: %d papers, %d questions",
            adapter.venue.key,
            venue_paper_count,
            len(venue_questions),
        )

    papers = list(papers_by_id.values())
    if not papers:
        raise RuntimeError("Ingestion produced zero papers; aborting database build.")

    # 2. Classify broad areas and compute 2D layout + optional semantic neighbors
    categories = [
        classify_paper(p.title, p.source_topic, p.abstract) for p in papers
    ]
    engine = layout_engine or create_layout_engine(
        layout,
        embedding_model=embedding_model,
        cache_dir=embeddings_dir,
    )
    layout_result = engine.compute(papers, categories)

    # 3. Write into staging SQLite database and atomically swap
    db_path.parent.mkdir(parents=True, exist_ok=True)
    staging = db_path.with_name(f"{db_path.name}.part.{os.getpid()}")
    staging.unlink(missing_ok=True)

    updated_at = dt.datetime.now(dt.UTC).isoformat()
    sources_meta = {
        feed.filename: feed.url
        for adapter in adapters
        for feed in adapter.feeds
    }
    centers_meta = {
        cat: [xy[0], xy[1]] for cat, xy in layout_result.category_centers.items()
    }

    conn = sqlite3.connect(staging)
    try:
        initialize_schema(conn)
        _insert_papers(
            conn,
            papers,
            categories,
            layout_result.coords,
            layout_result.cluster_assignments,
        )
        _insert_clusters(conn, layout_result.clusters)
        _insert_cluster_links(conn, layout_result.cluster_links)
        _insert_neighbors(conn, layout_result.neighbors)
        for question in all_questions:
            _insert_question(conn, question)

        conn.executemany(
            "INSERT INTO meta VALUES (?,?)",
            [
                ("schema_version", SCHEMA_VERSION),
                ("updated_at", updated_at),
                ("counts", json.dumps(counts)),
                ("sources", json.dumps(sources_meta)),
                ("layout_method", layout_result.method),
                ("layout_model", layout_result.model),
                ("category_centers", json.dumps(centers_meta)),
            ],
        )
        conn.execute("ANALYZE")
        conn.commit()
    except Exception:
        conn.close()
        staging.unlink(missing_ok=True)
        raise
    else:
        conn.close()

    os.replace(staging, db_path)
    duration = round(time.monotonic() - started, 3)
    db_bytes = db_path.stat().st_size
    LOGGER.info(
        "Database ready at %s (%.1f MiB, %d papers, layout=%s/%s, %d clusters, %d cluster links, %d neighbors, %.2fs)",
        db_path,
        db_bytes / 1_048_576,
        len(papers),
        layout_result.method,
        layout_result.model,
        len(layout_result.clusters),
        len(layout_result.cluster_links),
        len(layout_result.neighbors),
        duration,
    )
    return BuildReport(
        counts=counts,
        question_count=len(all_questions),
        duration_seconds=duration,
        db_bytes=db_bytes,
        updated_at=updated_at,
        layout_method=layout_result.method,
        layout_model=layout_result.model,
        neighbor_count=len(layout_result.neighbors),
        cluster_count=len(layout_result.clusters),
        cluster_link_count=len(layout_result.cluster_links),
    )
