# Space Flight Mode (Cluster-to-Cluster Navigation)

## Problem

Right now, exploring the UMAP map requires either typing a search query or manually zooming and panning around 25k dots. That works when you know what you want, but makes it harder to browse adjacent subfields across NeurIPS, ICLR, ICML, and CVPR.

This feature adds cluster-to-cluster navigation directly on the map: jumping between nearby semantic clusters, finding the shortest bridge between two distant topics, tracking visited clusters locally, and running an optional auto-advance tour.

## UX Behavior

### 1. Flight Deck HUD
A collapsible panel docked on the bottom-left of the map canvas (hidden when the index is built with `--layout hash` and has no clusters):

- **Current cluster:** label, paper count, and 4-venue split bar.
- **Nearby jumps:** 3–4 closest clusters in embedding space with cosine similarity (e.g., `Neural Surface Reconstruction · 91%`). Clicking one flies the camera there and updates the paper list.
- **Controls:**
  - `Jump` (`J`): move to the nearest unvisited neighbor cluster.
  - `Random` (`R`): jump to a random unvisited cluster.
  - `Back` / `Forward` (`[` / `]`): step through the session's jump history.
- **Session trail:** draw a thin line connecting visited clusters on the canvas.

### 2. Parabolic Camera Animation
When jumping from cluster A to cluster B, replace the flat pan in `PaperMapController` with `warpTo(cx, cy, zoom)`:

- Compute Euclidean distance `d` between start and target in normalized `[0, 1]` map coordinates.
- Zoom out smoothly toward an intermediate zoom `z_mid = min(z_start, z_end, max(0.85, 0.45 / d))` at the midpoint, then zoom back into the destination (`550–950 ms` depending on `d`).
- Optionally draw faint directional streak lines during the middle of the jump.
- If `prefers-reduced-motion: reduce` is set, skip the animation and snap directly to the destination.

### 3. Shortest Path Between Two Clusters
Let users pick any origin and destination cluster to see how two topics connect:

- Calls `GET /api/clusters/path?from=<id>&to=<id>`.
- Highlights the multi-hop route on the canvas and lets the user step through each intermediate cluster (or click `Fly route` to step automatically).

### 4. Local Progress (Star Chart)
Store visited cluster IDs and opened venues in `localStorage` (`conferenceAtlasFlightChart`):

- Show a small counter in the HUD: e.g., `14 / 158 clusters visited`.
- Add a `Dim unvisited` toggle on the map so explored clusters stand out against unvisited ones.
- Keep it local-only (no accounts, no telemetry).

### 5. Autopilot Tour
A `Play / Pause` (`P`) button in the HUD that advances every 6 seconds through a preset queue:

- **Cross-venue hotspots:** top 10 clusters by venue convergence (`>= 50` papers).
- **Unvisited clusters:** walks through clusters not yet in `localStorage`.
- Any manual pan, zoom, or click pauses autopilot immediately.

---

## Backend Changes

### Schema v5 (`src/conference_atlas/storage/schema.py`)
Add `cluster_links` to store top-8 nearest neighbors per cluster centroid (~1,264 rows for 158 clusters):

```sql
CREATE TABLE cluster_links (
    source_cluster_id INTEGER NOT NULL,
    target_cluster_id INTEGER NOT NULL,
    similarity REAL NOT NULL,
    rank INTEGER NOT NULL,
    PRIMARY KEY (source_cluster_id, rank)
);

CREATE INDEX cluster_links_source_idx ON cluster_links(source_cluster_id);
```

### Build Pipeline (`src/conference_atlas/ingestion/layout.py`, `pipeline.py`)
1. Average and L2-normalize the member embeddings for each cluster to get a `(K, D)` centroid matrix.
2. Compute pairwise cosine similarities (`centroids @ centroids.T`) and keep the top 8 neighbors per cluster.
3. If the resulting graph has disconnected components, link the closest pair across components so every pair of clusters has a path.
4. Persist `cluster_links` during `build_database()`.

### Repository & API (`storage/repository.py`, `web/server.py`)
- **`GET /api/clusters`**: include each cluster's top `neighbors` (`id`, `label`, `similarity`, `x`, `y`) so jumping requires no extra requests.
- **`GET /api/clusters/path?from=<int>&to=<int>`**: run Dijkstra over the symmetrized `cluster_links` graph with edge weight `(1 - sim)^2` (favors smooth intermediate hops over a single weak jump). Return `200` with ordered `hops`, `400` on invalid params, `404` if a cluster does not exist.

---

## Implementation Plan

1. **Backend:** Add `cluster_links` (schema v5), centroid graph generation in `layout.py`, `find_cluster_path()` in `repository.py`, `GET /api/clusters/path` in `server.py`, and tests in `test_layout.py` + `test_server_api.py`.
2. **Canvas flight:** Add `warpTo()`, session trail rendering, route highlight, and `Dim unvisited` mode in `static/js/map.js`.
3. **Flight HUD:** Add `static/js/flight.js` for the HUD panel, jump history, `localStorage` state, shortest-path picker, keyboard shortcuts, and autopilot timer; wire into `main.js`, `index.html`, and `styles.css`.

## Edge Cases & Constraints

- **No clusters (`--layout hash`):** hide the Flight Deck HUD completely; keep existing map controls untouched.
- **Single-venue builds (`--venues CVPR`):** cluster links and shortest paths still work; venue counts reflect only indexed venues.
- **Mobile:** collapse the HUD to a single compact bar with `Jump` / `Random` and an expandable list.
- **Zero runtime deps:** stay on stdlib Python + 2D HTML5 Canvas (no WebGL/Three.js, no audio).
