# Conference Atlas Architecture

## Design Goals

1. **Zero third-party runtime dependencies:** The full ingestion pipeline, SQLite/FTS5 query engine, HTTP API, and ES-module web UI run with stock Python 3.11+ and a modern browser.
2. **Single source of truth for venue metadata:** Conference keys, colors, ordering, descriptions, and upstream provenance live once in `conference_atlas.config.VENUES` and are served dynamically to the UI via `GET /api/meta`.
3. **Atomic, zero-downtime rebuilds:** `ingestion.pipeline.build_database()` writes into a PID-scoped staging file (`atlas.db.part.<pid>`), validates non-empty ingestion, runs `ANALYZE`, closes the handle, and atomically swaps via `os.replace()`. Read-only request connections continue serving the previous index until the swap completes.
4. **Strict layer separation:**
   - `domain/` — pure frozen dataclasses, TeX/HTML normalization, and exploratory topic classification + deterministic BLAKE2b 2D layout. Zero I/O.
   - `ingestion/` — `VenueAdapter` abstraction, resilient stdlib `urllib.request` feed fetcher with retries/backoff, per-venue parsers (`sources/*.py`), and pipeline orchestration.
   - `storage/` — versioned SQLite + FTS5 schema and read-only `AtlasRepository` with strict connection closing (`finally: conn.close()`), safe FTS5 prefix query quoting, and CSV formula-injection neutralization.
   - `web/` — `RefreshManager` (lock-protected state machine), `AtlasHTTPHandler` (security headers, proper HTTP status codes, JSON/CSV endpoints, static ES-module serving).

## Data Flow

```text
Upstream Feeds (HTTPS)
        │  FeedFetcher (urllib, retry + exponential backoff, atomic .gz write)
        ▼
  data/seed/*.gz  (offline reproducible snapshots)
        │  VenueAdapter.iter_papers() / iter_questions()
        ▼
  build_database() -> data/atlas.db.part.<pid>
        │  classify_paper() + compute_map_position()
        │  batched executemany() + FTS5 indexing + ANALYZE
        │  os.replace()
        ▼
  data/atlas.db (read-only URI connections per request)
        │  AtlasRepository
        ▼
  AtlasHTTPHandler (/api/* + ES-module static UI)
```

## Database Schema (v3)

- `papers`: Normalized cross-conference paper records (`id`, `conference`, `year`, `title`, `authors`, `abstract`, `summary`, `category`, `source_topic`, `url`, `openreview_url`, `keywords`, `x`, `y`, `extra_json`).
- `paper_search`: FTS5 virtual table (`unicode61 remove_diacritics 2`) indexing `title`, `authors`, `abstract`, `summary`, `topic`, `category` with BM25 column weights `(0, 8, 3, 1, 3, 2, 1)`.
- `paper_neighbors`: Precomputed top-k cross-conference semantic neighbors (`paper_id`, `neighbor_id`, `similarity`, `rank`) populated by `--layout tfidf-umap` or `--layout neural-umap`.
- `questions` & `question_search` & `question_papers`: NeurIPS shared research questions, checked answer syntheses, and many-to-many paper links.
- `meta`: `schema_version`, `updated_at`, `counts`, `sources`, `layout_method`, `layout_model`, and `category_centers`.

## Pluggable Map Layout & Neighbor Engines (`ingestion/layout.py`)

| Layout Mode | Extra Required | Coordinates | Cross-Conference Neighbors |
| --- | --- | --- | --- |
| `hash` (default) | None (stdlib only) | Deterministic BLAKE2b disc around area centers | Same broad-area fallback |
| `tfidf-umap` | `.[semantic-cpu]` | TF-IDF (1–2 grams) → 128-dim TruncatedSVD → 2D cosine UMAP | Exact batched cosine top-6 (`paper_neighbors`) |
| `neural-umap` | `.[semantic-neural]` | SentenceTransformers (`BAAI/bge-small-en-v1.5`, incremental `.npz` cache) → 2D cosine UMAP | Exact batched cosine top-6 (`paper_neighbors`) |

## Adding a New Conference Venue

1. Add a `VenueSpec` entry to `VENUES` in `src/conference_atlas/config.py`.
2. Add a pill color rule `.pill.<key>` in `src/conference_atlas/web/static/css/styles.css`.
3. Implement a `VenueAdapter` subclass in `src/conference_atlas/ingestion/sources/<venue>.py` declaring `venue`, `feeds`, and `iter_papers(seed_dir)`.
4. Register an instance in `ALL_ADAPTERS` inside `src/conference_atlas/ingestion/registry.py`.
5. Add unit tests for the new adapter in `tests/test_sources.py`.

The CLI (`--venues`), `/api/meta`, overview cards, stacked topic chart, filter tabs, and interactive map update automatically.
