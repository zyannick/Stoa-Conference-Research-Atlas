# Stoa Conference Research Atlas

A local-first, zero-runtime-dependency **Cross-Conference Research Observatory** indexing **25,000+ accepted papers** across **NeurIPS, ICLR, ICML, and CVPR 2026** in a single SQLite + FTS5 database with neural UMAP coordinates, unsupervised micro-clusters, and cross-conference semantic neighbor arcs.

## Highlights

- **Four flagship venues in one observatory:** NeurIPS 2026, ICLR 2026 (deduplicated across oral/poster sessions), ICML 2026 (PMLR v306), and CVPR 2026 (IEEE/CVF Open Access with PDFs, supplemental archives, arXiv links, abstracts, and BibTeX).
- **Zero third-party runtime dependencies:** The web server and query engine run on stock Python 3.11+ (`sqlite3`, `http.server`, `urllib.request`, `gzip`). No Node bundler, no external database server, no `curl` binary required.
- **Interactive UMAP Observatory:** Cursor-anchored deep zoom (`0.65×`–`45×`), smooth animated camera framing, `32×32` spatial hash grid hover, dimmed constellation background context, **Venue / Area / Cluster** color modes, progressive clickable zoom labels, and glowing **semantic neighbor constellation arcs**.
- **Unsupervised Cross-Conference Micro-Clusters:** Spherical `MiniBatchKMeans` + title c-TF-IDF discovers ~158 semantic micro-clusters with normalized Shannon-entropy **convergence scores** and 4-venue spectral bars to distinguish cross-venue hotspots from venue-exclusive frontiers.
- **Pluggable Layout & Embedding Pipeline:** Build with zero-dependency `--layout hash`, lightweight CPU `--layout tfidf-umap`, or GPU-accelerated `--layout neural-umap` (`BAAI/bge-small-en-v1.5` with content-addressed incremental `.npz` vector caching).
- **NeurIPS Research Question Explorer:** Browse 882 shared research questions with checked cross-paper consensus, disagreements, and open gaps.

## Quickstart

### 1. Clone and fetch upstream conference feeds

Conference snapshots are not committed to this repository to respect upstream data provenance. Fetch them locally once:

```sh
git clone https://github.com/zyannick/Stoa-Conference-Research-Atlas.git
cd Stoa-Conference-Research-Atlas

# Fetch public NeurIPS, ICLR, ICML, and CVPR 2026 feeds and build a fast local index
make refresh

# (Optional) Enrich all 4,042 CVPR 2026 papers with abstracts via arXiv + CVF HTML
make enrich-cvpr

# Launch the web explorer at http://127.0.0.1:8766
make serve
```

### 2. Enable Neural Embeddings + UMAP + Micro-Clusters (Recommended)

The runtime server still requires zero third-party packages; optional ML extras are used only at build time:

```sh
python3 -m venv .venv && . .venv/bin/activate

# Option A — Full neural embeddings + UMAP (auto-uses CUDA GPU if available; caches vectors in data/embeddings/)
pip install -e ".[semantic-neural]"
make build-neural

# Option B — Lightweight CPU-only semantic layout (TF-IDF + TruncatedSVD + UMAP, no model download)
pip install -e ".[semantic-cpu]"
make build-tfidf
```

On macOS, you can also double-click `scripts/start.command`.

## CLI Reference

```sh
conference-atlas build --online                                # Fetch feeds & build index
conference-atlas build --offline --layout hash                 # Fast zero-dep rebuild from cached feeds
conference-atlas build --offline --layout tfidf-umap           # CPU TF-IDF + SVD + UMAP + clusters + k-NN
conference-atlas build --offline --layout neural-umap          # SentenceTransformers + UMAP + clusters + k-NN
conference-atlas build --offline --layout neural-umap \
  --embedding-model all-MiniLM-L6-v2                           # Override neural embedding model
conference-atlas build --offline --venues CVPR ICLR            # Build a subset of venues
conference-atlas enrich-cvpr                                   # Cache CVPR 2026 abstracts (arXiv + CVF HTML)
conference-atlas stats                                         # Show DB size, layout, venue & area counts
conference-atlas serve --port 8766 --open                      # Run local server (loopback only by default)
```

Environment overrides:
- `ATLAS_DB_PATH` (default: `<repo>/data/atlas.db`)
- `ATLAS_SEED_DIR` (default: `<repo>/data/seed`)
- `ATLAS_EMBEDDINGS_DIR` (default: `<repo>/data/embeddings`)
- `ATLAS_HOST` (default: `127.0.0.1`)
- `ATLAS_PORT` (default: `8766`)
- `ATLAS_LOG_LEVEL` (default: `INFO`)

## Repository Layout

```text
├── data/
│   ├── seed/                      # Local compressed snapshots (gitignored; fetched via `make refresh`)
│   ├── embeddings/                # Local incremental neural vector cache (gitignored)
│   └── atlas.db                   # Generated SQLite + FTS5 index (gitignored)
├── docs/
│   └── ARCHITECTURE.md            # System architecture, schema, and venue extension guide
├── Feature.md                     # Upcoming Space Flight Mode ("Atlas Flight Deck") specification
├── scripts/
│   └── start.command              # macOS double-click launcher
├── src/conference_atlas/
│   ├── config.py                  # Settings and single-source-of-truth venue registry
│   ├── cli.py                     # Unified CLI (serve, build, enrich-cvpr, stats)
│   ├── domain/                    # Typed dataclasses, TeX normalizer, area taxonomy
│   ├── ingestion/                 # Resilient feed fetcher, layout engines, atomic pipeline, adapters
│   │   └── sources/               # neurips.py, iclr.py, icml.py, cvpr.py
│   ├── storage/                   # Versioned SQLite/FTS5 schema (v4) and read-only repository
│   └── web/                       # HTTP server, thread-safe refresh manager, ES-module Observatory UI
└── tests/                         # Unit, pipeline, repository, layout, and live HTTP API tests
```

## HTTP API

| Method & Path | Description |
| --- | --- |
| `GET /api/health` | Liveness and database readiness (`schema_version`, paper count, `updated_at`) |
| `GET /api/meta` | Venue specs, counts, layout metadata, topic-by-venue matrix, map cluster centers |
| `GET /api/clusters` | Unsupervised micro-clusters with keywords, 4-venue splits, and convergence scores |
| `GET /api/map` | Compact `[id, title, conference, category, x, y, cluster_id]` coordinate array |
| `GET /api/map-ids` | Paper IDs matching active search/filter parameters |
| `GET /api/papers` | Paginated FTS5 search (`q`, `conference`, `category`, `cluster`, `ids`, `sort`, `page`) |
| `GET /api/paper?id=...` | Full paper record, cluster info, linked questions, and semantic neighbors (`404` if missing) |
| `GET /api/questions` | Paginated NeurIPS research questions (`q`, `category`, `status`, `page`) |
| `GET /api/question?id=...` | Detailed question synthesis and linked papers (`404` if missing) |
| `GET /api/export.csv` | Formula-safe CSV export of the current filtered paper query |
| `GET /api/refresh` | Background refresh status snapshot |
| `POST /api/refresh` | Trigger an asynchronous online feed refresh (`202` started / `409` already running) |

## Development & Verification

```sh
pip install -e ".[dev]"
make test        # Unit + integration + live HTTP server tests
make lint        # ruff check & format check
make typecheck   # strict mypy typechecking
```

## Data Sources & Attribution

- **NeurIPS 2026:** [Jay Alammar's NeurIPS 2026 guide](https://jalammar.github.io/neurips_2026/index.html) and public data exports.
- **ICLR 2026:** [Official ICLR 2026 virtual conference](https://iclr.cc/virtual/2026/papers.html) paper and abstract feeds.
- **ICML 2026:** [PMLR Volume 306](https://proceedings.mlr.press/v306/) index and BibTeX bibliography.
- **CVPR 2026:** [IEEE/CVF Open Access CVPR 2026](https://openaccess.thecvf.com/CVPR2026?day=all) proceedings (and arXiv / CVF abstract pages).

> **Data licensing note:** This repository contains source code only (MIT licensed). Upstream conference metadata and abstracts belong to their respective authors, publishers, and curators. The NeurIPS 2026 guide states that no reuse license has been set—do not redistribute its downloaded exports without the creator's permission.
