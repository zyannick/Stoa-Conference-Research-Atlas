"""Unified command-line interface for Conference Atlas."""

from __future__ import annotations

import argparse
import logging
import sys
import webbrowser
from collections.abc import Sequence
from pathlib import Path

from conference_atlas import __version__
from conference_atlas.config import VENUES, Settings
from conference_atlas.ingestion.enrich_cvpr import enrich_cvpr_abstracts
from conference_atlas.ingestion.layout import (
    DEFAULT_NEURAL_MODEL,
    VALID_LAYOUTS,
    MissingDependencyError,
)
from conference_atlas.ingestion.pipeline import build_database
from conference_atlas.storage.repository import AtlasRepository
from conference_atlas.web.refresh_manager import RefreshManager
from conference_atlas.web.server import AtlasApplication, create_server


def _configure_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


def _add_common_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--db", type=Path, default=None, help="Path to SQLite atlas database")
    parser.add_argument("--seed-dir", type=Path, default=None, help="Directory of .gz feed snapshots")
    parser.add_argument(
        "--log-level",
        default=None,
        choices=("DEBUG", "INFO", "WARNING", "ERROR"),
        help="Logging verbosity",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="conference-atlas",
        description="Local-first cross-conference ML paper explorer (NeurIPS, ICLR, ICML, CVPR 2026).",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    serve_cmd = subparsers.add_parser("serve", help="Run the local web explorer and API server")
    _add_common_args(serve_cmd)
    serve_cmd.add_argument("--host", default=None, help="Bind host (default: 127.0.0.1)")
    serve_cmd.add_argument("--port", type=int, default=None, help="Bind port (default: 8766)")
    serve_cmd.add_argument("--open", action="store_true", help="Open the UI in the default browser")

    build_cmd = subparsers.add_parser("build", help="Build or refresh the local SQLite index")
    _add_common_args(build_cmd)
    mode = build_cmd.add_mutually_exclusive_group()
    mode.add_argument(
        "--offline",
        action="store_true",
        default=True,
        help="Rebuild from local compressed snapshots (default)",
    )
    mode.add_argument(
        "--online",
        action="store_true",
        help="Fetch fresh upstream feeds before rebuilding",
    )
    build_cmd.add_argument(
        "--venues",
        nargs="+",
        choices=[v.key for v in VENUES],
        default=None,
        help="Optional subset of venues to ingest",
    )
    build_cmd.add_argument(
        "--layout",
        choices=VALID_LAYOUTS,
        default="hash",
        help="2D map & neighbor layout engine: hash (zero-dep), tfidf-umap (CPU), or neural-umap (SentenceTransformers)",
    )
    build_cmd.add_argument(
        "--embedding-model",
        default=DEFAULT_NEURAL_MODEL,
        help=f"SentenceTransformers model name for --layout neural-umap (default: {DEFAULT_NEURAL_MODEL})",
    )
    build_cmd.add_argument(
        "--embeddings-dir",
        type=Path,
        default=None,
        help="Directory for cached neural embeddings (.npz)",
    )

    stats_cmd = subparsers.add_parser("stats", help="Display index statistics and venue counts")
    _add_common_args(stats_cmd)

    enrich_cmd = subparsers.add_parser(
        "enrich-cvpr",
        help="Fetch and cache CVPR 2026 abstracts from arXiv and CVF OpenAccess HTML",
    )
    _add_common_args(enrich_cmd)
    enrich_cmd.add_argument(
        "--arxiv-only",
        action="store_true",
        help="Only fetch abstracts via the fast arXiv batch API (skip CVF HTML fallback)",
    )

    return parser


def _cmd_serve(args: argparse.Namespace) -> int:
    settings = Settings.from_env(
        db_path=args.db,
        seed_dir=args.seed_dir,
        host=args.host,
        port=args.port,
        log_level=args.log_level,
    )
    _configure_logging(settings.log_level)

    if not settings.db_path.exists():
        print(
            f"Missing database at {settings.db_path}.\n"
            "Build it offline first with: conference-atlas build --offline",
            file=sys.stderr,
        )
        return 1

    repository = AtlasRepository(settings.db_path)
    refresh_manager = RefreshManager(settings.db_path, settings.seed_dir)
    app = AtlasApplication(repository=repository, refresh_manager=refresh_manager)
    server = create_server(app, host=settings.host, port=settings.port)
    url = f"http://{settings.host}:{server.server_port}/"
    print(f"Conference Atlas v{__version__}: {url}", flush=True)
    print(f"Database: {settings.db_path}", flush=True)
    print("Press Ctrl+C to stop.", flush=True)

    if args.open:
        webbrowser.open(url)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def _cmd_build(args: argparse.Namespace) -> int:
    settings = Settings.from_env(
        db_path=args.db,
        seed_dir=args.seed_dir,
        embeddings_dir=args.embeddings_dir,
        log_level=args.log_level,
    )
    _configure_logging(settings.log_level)

    try:
        report = build_database(
            settings.db_path,
            settings.seed_dir,
            online=bool(args.online),
            venue_keys=args.venues,
            layout=args.layout,
            embedding_model=args.embedding_model,
            embeddings_dir=settings.embeddings_dir,
        )
    except MissingDependencyError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(
        f"Built {settings.db_path} ({report.db_bytes / 1_048_576:.1f} MiB) "
        f"in {report.duration_seconds:.2f}s"
    )
    print(f"Layout:     {report.layout_method} ({report.layout_model})")
    for venue, count in report.counts.items():
        print(f"  {venue:<10} {count:>7,} papers")
    print(
        f"  {'Total':<10} {report.total_papers:>7,} papers | "
        f"{report.question_count:,} questions | "
        f"{report.cluster_count:,} clusters | "
        f"{report.neighbor_count:,} semantic neighbor links"
    )
    return 0


def _cmd_enrich_cvpr(args: argparse.Namespace) -> int:
    settings = Settings.from_env(seed_dir=args.seed_dir, log_level=args.log_level)
    _configure_logging(settings.log_level)
    summary = enrich_cvpr_abstracts(
        settings.seed_dir,
        include_cvf_html=not bool(args.arxiv_only),
    )
    print(
        f"CVPR abstracts ready: {summary['total_abstracts']:,}/{summary['total_papers']:,} "
        f"(+{summary['arxiv_fetched']:,} arXiv, +{summary['cvf_fetched']:,} CVF HTML)"
    )
    return 0


def _cmd_stats(args: argparse.Namespace) -> int:
    settings = Settings.from_env(db_path=args.db, seed_dir=args.seed_dir, log_level=args.log_level)
    _configure_logging(settings.log_level)

    if not settings.db_path.exists():
        print(f"No database found at {settings.db_path}", file=sys.stderr)
        return 1

    stats = AtlasRepository(settings.db_path).get_stats()
    layout = stats["layout"]
    print(f"Conference Atlas Index ({stats['db_path']})")
    print(f"Size:       {stats['db_bytes'] / 1_048_576:.1f} MiB")
    print(f"Updated:    {stats['updated_at']}")
    print(f"Layout:     {layout['method']} ({layout['model']})")
    print(f"Papers:     {stats['total_papers']:,}")
    print(f"Clusters:   {stats['clusters']:,} ({stats['cluster_links']:,} graph links)")
    print(f"Questions:  {stats['questions']:,}")
    print(f"Neighbors:  {stats['neighbors']:,}")
    print("\nBy venue:")
    for row in stats["counts"]:
        print(f"  {row['conference']:<12} {row['count']:>7,}")
    print("\nBy broad area:")
    for row in stats["categories"]:
        print(f"  {row['category']:<26} {row['count']:>7,}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "serve":
        return _cmd_serve(args)
    if args.command == "build":
        return _cmd_build(args)
    if args.command == "stats":
        return _cmd_stats(args)
    if args.command == "enrich-cvpr":
        return _cmd_enrich_cvpr(args)
    parser.error(f"Unknown command: {args.command}")
