/**
 * Atlas Observatory Interactive Canvas Map (with Space Flight Warp Engine)
 *
 * Features:
 * - Cursor-anchored smooth deep zoom (0.65x to 45x) + touch pinch-zoom
 * - Animated cubic ease-out flyTo/fitPoints AND parabolic warpTo() orbital jumps
 * - Subtle directional starfield warp streaks (honors prefers-reduced-motion)
 * - 32x32 spatial hash grid for O(1) 60fps hover & click across 25k+ papers
 * - Dimmed constellation background context & optional "Dim unvisited" Star Chart mode
 * - Color-by modes: Venue | Area | Cluster
 * - Progressive clickable semantic zoom labels (Broad Areas -> Micro-Clusters)
 * - Glowing semantic neighbor arcs, session flight trail, and wormhole route overlay
 */

import { $, $$, esc, fmt } from "./api.js";

const AREA_PALETTE = {
  "Language models": "#c7ed9a",
  "Agents & RL": "#66c2ae",
  "Vision & multimodal": "#69b7e8",
  "Generative models": "#aa9bff",
  "Safety & evaluation": "#f4b781",
  "AI for science": "#f28b9c",
  "Optimization & theory": "#e8d67e",
  "Graphs & structured data": "#86e0d2",
  "Data & systems": "#b2c7e8",
  "Other research": "#8896a6",
};

const GRID_SIZE = 32;
const MIN_ZOOM = 0.65;
const MAX_ZOOM = 45;

// Deterministic normalized coordinates for subtle mid-warp starfield streaks
const WARP_SEEDS = Array.from({ length: 36 }, (_, idx) => ({
  x: ((idx * 0.6180339887) % 1),
  y: (((idx * 0.3819660113) + 0.17) % 1),
  len: 18 + (idx % 5) * 9,
}));

function prefersReducedMotion() {
  return (
    typeof window !== "undefined" &&
    window.matchMedia &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

function clusterColor(clusterId) {
  if (clusterId == null || clusterId < 0) return "#7c8a99";
  const hue = (clusterId * 137.508) % 360;
  return `hsl(${hue.toFixed(1)}, 72%, 68%)`;
}

export class PaperMapController {
  constructor(state, { onSelectPaper, onSelectCategory, onSelectCluster, onManualInteraction }) {
    this.state = state;
    this.onSelectPaper = onSelectPaper;
    this.onSelectCategory = onSelectCategory;
    this.onSelectCluster = onSelectCluster;
    this.onManualInteraction = onManualInteraction || (() => {});

    // Camera state in normalized world coordinates [0, 1] x [0, 1]
    this.cx = 0.5;
    this.cy = 0.5;
    this.zoom = 1.0;
    this.colorMode = "conference"; // 'conference' | 'category' | 'cluster'

    this.animRaf = 0;
    this.moveFrame = 0;
    this.warpState = null; // { progress, dirX, dirY } while a parabolic warp is active

    this.pointers = new Map();
    this.dragging = false;
    this.dragMoved = false;
    this.dragStart = null;
    this.pinchDist = 0;

    this.grid = [];
    this.labelHitBoxes = [];
    this.hoveredLabel = null;
    this.hoveredPoint = null;
  }

  bind() {
    const canvas = $("#paperMap");
    if (!canvas) return;

    new ResizeObserver(() => this.resize()).observe(canvas);

    canvas.addEventListener("pointerdown", (event) => {
      this._cancelAnim();
      this.onManualInteraction();
      this.pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
      canvas.setPointerCapture(event.pointerId);
      if (this.pointers.size === 1) {
        this.dragging = true;
        this.dragMoved = false;
        this.dragStart = [event.clientX, event.clientY];
      } else if (this.pointers.size === 2) {
        this.dragging = false;
        this.pinchDist = this._currentPinchDistance();
      }
    });

    canvas.addEventListener("pointermove", (event) => this._onPointerMove(event));

    const releasePointer = (event) => {
      const wasSingleClick =
        this.pointers.size === 1 && !this.dragMoved && event.type === "pointerup";
      this.pointers.delete(event.pointerId);
      if (canvas.hasPointerCapture(event.pointerId)) {
        canvas.releasePointerCapture(event.pointerId);
      }
      if (this.pointers.size === 0) {
        this.dragging = false;
      }
      if (wasSingleClick) {
        this._handleClick(event.clientX, event.clientY);
      }
    };

    canvas.addEventListener("pointerup", releasePointer);
    canvas.addEventListener("pointercancel", releasePointer);
    canvas.addEventListener("pointerleave", () => {
      const tip = $("#mapTooltip");
      if (tip) tip.hidden = true;
      this.hoveredLabel = null;
      this.hoveredPoint = null;
    });

    canvas.addEventListener(
      "wheel",
      (event) => {
        event.preventDefault();
        this.onManualInteraction();
        const rect = canvas.getBoundingClientRect();
        const factor = event.deltaY < 0 ? 1.18 : 1 / 1.18;
        this.zoomAt(event.clientX - rect.left, event.clientY - rect.top, factor);
      },
      { passive: false }
    );

    $("#zoomIn").onclick = () => {
      this.onManualInteraction();
      this._zoomCenter(1.45);
    };
    $("#zoomOut").onclick = () => {
      this.onManualInteraction();
      this._zoomCenter(1 / 1.45);
    };
    $("#zoomFit").onclick = () => this.fitActiveFilter();
    $("#zoomReset").onclick = () => {
      this.onManualInteraction();
      this.flyTo(0.5, 0.5, 1.0);
    };

    $$("[data-color-mode]").forEach((btn) => {
      btn.addEventListener("click", () => {
        this.colorMode = btn.dataset.colorMode;
        $$("[data-color-mode]").forEach((el) =>
          el.classList.toggle("active", el.dataset.colorMode === this.colorMode)
        );
        this.updateLegend();
        this.render();
      });
    });
  }

  rebuildSpatialIndex() {
    this.grid = Array.from({ length: GRID_SIZE * GRID_SIZE }, () => []);
    for (const pt of this.state.map) {
      const gx = Math.min(GRID_SIZE - 1, Math.max(0, Math.floor(pt[4] * GRID_SIZE)));
      const gy = Math.min(GRID_SIZE - 1, Math.max(0, Math.floor(pt[5] * GRID_SIZE)));
      this.grid[gy * GRID_SIZE + gx].push(pt);
    }
  }

  updateLegend() {
    const el = $("#mapLegend");
    if (!el) return;
    if (this.colorMode === "conference") {
      el.innerHTML = this.state.venues
        .map(
          (v) =>
            `<span><i class="legend-dot" style="background:${esc(v.color)}"></i>${esc(v.key)}</span>`
        )
        .join("");
    } else if (this.colorMode === "category") {
      const topAreas = [
        "Language models",
        "Agents & RL",
        "Vision & multimodal",
        "Generative models",
        "Safety & evaluation",
      ];
      el.innerHTML = topAreas
        .map(
          (a) =>
            `<span><i class="legend-dot" style="background:${AREA_PALETTE[a]}"></i>${esc(a.split(" ")[0])}</span>`
        )
        .join("");
    } else {
      el.innerHTML = `<span><i class="legend-dot" style="background:linear-gradient(90deg,#66c2ae,#aa9bff,#f4b781,#69b7e8)"></i>Colored by semantic micro-cluster</span>`;
    }
  }

  resize() {
    const canvas = $("#paperMap");
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const ratio = devicePixelRatio || 1;
    canvas.width = Math.round(rect.width * ratio);
    canvas.height = Math.round(rect.height * ratio);
    this.render();
  }

  _viewportDims() {
    const canvas = $("#paperMap");
    if (!canvas) return { w: 0, h: 0, ratio: 1 };
    const ratio = devicePixelRatio || 1;
    return { w: canvas.width / ratio, h: canvas.height / ratio, ratio };
  }

  _toPixel(wx, wy, w, h) {
    return [(wx - this.cx) * this.zoom * w + w / 2, (wy - this.cy) * this.zoom * h + h / 2];
  }

  _toWorld(px, py, w, h) {
    return [(px - w / 2) / (this.zoom * w) + this.cx, (py - h / 2) / (this.zoom * h) + this.cy];
  }

  zoomAt(px, py, factor) {
    this._cancelAnim();
    const { w, h } = this._viewportDims();
    if (!w || !h) return;
    const nextZoom = Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, this.zoom * factor));
    const [wx, wy] = this._toWorld(px, py, w, h);
    this.zoom = nextZoom;
    this.cx = wx - (px - w / 2) / (this.zoom * w);
    this.cy = wy - (py - h / 2) / (this.zoom * h);
    this.render();
  }

  _zoomCenter(factor) {
    const { w, h } = this._viewportDims();
    if (!w || !h) return;
    const targetZoom = Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, this.zoom * factor));
    this.flyTo(this.cx, this.cy, targetZoom, 240);
  }

  flyTo(targetCx, targetCy, targetZoom, durationMs = 420) {
    this._cancelAnim();
    const clampedZoom = Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, targetZoom));
    if (prefersReducedMotion() || durationMs <= 0) {
      this.cx = targetCx;
      this.cy = targetCy;
      this.zoom = clampedZoom;
      this.render();
      return;
    }

    const start = { cx: this.cx, cy: this.cy, zoom: this.zoom };
    const t0 = performance.now();
    const step = (now) => {
      const p = Math.min(1, (now - t0) / durationMs);
      const ease = 1 - Math.pow(1 - p, 3);
      this.cx = start.cx + (targetCx - start.cx) * ease;
      this.cy = start.cy + (targetCy - start.cy) * ease;
      this.zoom = start.zoom + (clampedZoom - start.zoom) * ease;
      this.render();
      if (p < 1) {
        this.animRaf = requestAnimationFrame(step);
      } else {
        this.animRaf = 0;
      }
    };
    this.animRaf = requestAnimationFrame(step);
  }

  /**
   * Parabolic orbital jump: lifts camera out mid-flight, renders subtle starfield
   * warp streaks opposite camera velocity, and dives smoothly onto the target cluster.
   */
  warpTo(targetCx, targetCy, targetZoom = 5.5) {
    this._cancelAnim();
    const clampedZoom = Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, targetZoom));
    if (prefersReducedMotion()) {
      this.cx = targetCx;
      this.cy = targetCy;
      this.zoom = clampedZoom;
      this.render();
      return;
    }

    const startCx = this.cx;
    const startCy = this.cy;
    const startZoom = this.zoom;
    const dx = targetCx - startCx;
    const dy = targetCy - startCy;
    const dist = Math.hypot(dx, dy);

    // For tiny hops, use a quick smooth flyTo instead of a dramatic orbital lift-off
    if (dist < 0.03) {
      this.flyTo(targetCx, targetCy, clampedZoom, 380);
      return;
    }

    const durationMs = Math.max(550, Math.min(950, 520 + dist * 680));
    const apexZoom = Math.min(startZoom, clampedZoom, Math.max(0.85, 0.45 / Math.max(dist, 0.08)));
    const logZ0 = Math.log(startZoom);
    const logZMid = Math.log(apexZoom);
    const logZ1 = Math.log(clampedZoom);
    const dirX = dx / dist;
    const dirY = dy / dist;

    const t0 = performance.now();
    const step = (now) => {
      const p = Math.min(1, (now - t0) / durationMs);
      // Smooth cubic ease-in-out
      const u = p < 0.5 ? 4 * p * p * p : 1 - Math.pow(-2 * p + 2, 3) / 2;

      this.cx = startCx + dx * u;
      this.cy = startCy + dy * u;

      // Quadratic Bezier in log-zoom space gives a natural orbital arc
      const inv = 1 - u;
      const logZ = inv * inv * logZ0 + 2 * inv * u * logZMid + u * u * logZ1;
      this.zoom = Math.exp(logZ);

      this.warpState = p < 1 ? { progress: p, dirX, dirY } : null;
      this.render();

      if (p < 1) {
        this.animRaf = requestAnimationFrame(step);
      } else {
        this.animRaf = 0;
        this.warpState = null;
        this.render();
      }
    };
    this.animRaf = requestAnimationFrame(step);
  }

  warpToCluster(clusterId) {
    const cluster = this.state.clustersById?.[clusterId];
    if (!cluster) return;
    const memberPoints = this.state.map.filter((pt) => pt[6] === clusterId);
    let targetZoom = 5.2;
    if (memberPoints.length >= 4) {
      const xs = memberPoints.map((p) => p[4]).sort((a, b) => a - b);
      const ys = memberPoints.map((p) => p[5]).sort((a, b) => a - b);
      const lo = Math.floor(memberPoints.length * 0.08);
      const hi = Math.max(lo, Math.ceil(memberPoints.length * 0.92) - 1);
      const span = Math.max(xs[hi] - xs[lo], ys[hi] - ys[lo], 0.05);
      targetZoom = Math.min(10, Math.max(3.2, 0.58 / span));
    }
    this.warpTo(cluster.x, cluster.y, targetZoom);
  }

  fitPoints(points, { maxZoom = 12, useWarp = false } = {}) {
    if (!points || !points.length) {
      this.flyTo(0.5, 0.5, 1.0);
      return;
    }
    if (points.length === 1) {
      const zoom = Math.min(maxZoom, 6.5);
      if (useWarp) this.warpTo(points[0][4], points[0][5], zoom);
      else this.flyTo(points[0][4], points[0][5], zoom);
      return;
    }
    const xs = points.map((p) => p[4]).sort((a, b) => a - b);
    const ys = points.map((p) => p[5]).sort((a, b) => a - b);
    const lo = Math.floor(points.length * 0.04);
    const hi = Math.max(lo, Math.ceil(points.length * 0.96) - 1);
    const minX = xs[lo];
    const maxX = xs[hi];
    const minY = ys[lo];
    const maxY = ys[hi];
    const span = Math.max(maxX - minX, maxY - minY, 0.04);
    const targetZoom = Math.min(maxZoom, Math.max(1.0, 0.72 / span));
    const cx = (minX + maxX) / 2;
    const cy = (minY + maxY) / 2;
    if (useWarp) {
      this.warpTo(cx, cy, targetZoom);
    } else {
      this.flyTo(cx, cy, targetZoom);
    }
  }

  fitActiveFilter({ useWarp = false } = {}) {
    if (!this.state.mapReady) return;
    if (this.state.paper.clusterId !== null && useWarp) {
      this.warpToCluster(this.state.paper.clusterId);
      return;
    }
    if (!this._hasActiveFilter()) {
      this.flyTo(0.5, 0.5, 1.0);
      return;
    }
    const matching = this.state.map.filter((pt) => this._isMatch(pt));
    this.fitPoints(matching, { useWarp });
  }

  focusPaper(paperId) {
    if (!this.state.mapReady) return;
    const pt = this.state.map.find((p) => p[0] === paperId);
    if (!pt) return;
    const targetZoom = Math.max(this.zoom, 3.8);
    this.flyTo(pt[4], pt[5], Math.min(targetZoom, 9), 380);
  }

  _cancelAnim() {
    if (this.animRaf) {
      cancelAnimationFrame(this.animRaf);
      this.animRaf = 0;
    }
    this.warpState = null;
  }

  _hasActiveFilter() {
    const p = this.state.paper;
    return Boolean(
      p.conference ||
        p.category ||
        p.clusterId !== null ||
        p.q ||
        p.savedOnly ||
        this.state.mapMatches !== null
    );
  }

  _isMatch(pt) {
    const p = this.state.paper;
    if (p.conference && pt[2] !== p.conference) return false;
    if (p.category && pt[3] !== p.category) return false;
    if (p.clusterId !== null && pt[6] !== p.clusterId) return false;
    if (this.state.mapMatches !== null && !this.state.mapMatches.has(pt[0])) return false;
    return true;
  }

  _pointColor(pt) {
    if (this.colorMode === "category") {
      return AREA_PALETTE[pt[3]] || "#9fb0c2";
    }
    if (this.colorMode === "cluster") {
      return clusterColor(pt[6]);
    }
    return this.state.venueColors[pt[2]] || "#c7ed9a";
  }

  render() {
    if (!this.state.mapReady) return;
    const canvas = $("#paperMap");
    const { w, h, ratio } = this._viewportDims();
    if (!w || !h) return;

    const ctx = canvas.getContext("2d");
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, w, h);

    // Subtle radial observatory backdrop glow
    const bgGrad = ctx.createRadialGradient(
      w * 0.5,
      h * 0.45,
      20,
      w * 0.5,
      h * 0.5,
      Math.max(w, h) * 0.72
    );
    bgGrad.addColorStop(0, "#152338");
    bgGrad.addColorStop(1, "#0b1322");
    ctx.fillStyle = bgGrad;
    ctx.fillRect(0, 0, w, h);

    // Subtle coordinate grid
    ctx.strokeStyle = "#ffffff09";
    ctx.lineWidth = 1;
    for (let x = 0; x < w; x += 68) {
      ctx.beginPath();
      ctx.moveTo(x, 0);
      ctx.lineTo(x, h);
      ctx.stroke();
    }
    for (let y = 0; y < h; y += 68) {
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(w, y);
      ctx.stroke();
    }

    const filtering = this._hasActiveFilter();
    const flight = this.state.flight || {};
    const dimUnvisited = Boolean(flight.dimUnvisited && flight.visitedClusters);
    const visitedSet = flight.visitedClusters;
    const dotSize = this.zoom > 8 ? 3.8 : this.zoom > 3 ? 2.7 : 1.9;
    let visibleMatches = 0;

    // Pass 1: Dimmed background constellation when filtering or using Star Chart fog-of-war
    if (filtering || dimUnvisited) {
      ctx.fillStyle = "#8aa0b8";
      ctx.globalAlpha = filtering ? 0.085 : 0.14;
      for (const pt of this.state.map) {
        const isUnvisited = dimUnvisited && !visitedSet.has(pt[6]);
        const isFilteredOut = filtering && !this._isMatch(pt);
        if (!isFilteredOut && !isUnvisited) continue;
        const [px, py] = this._toPixel(pt[4], pt[5], w, h);
        if (px < -4 || px > w + 4 || py < -4 || py > h + 4) continue;
        ctx.fillRect(px - 0.9, py - 0.9, 1.8, 1.8);
      }
    }

    // Pass 2: Active matching stars
    ctx.globalAlpha = filtering ? 0.9 : 0.78;
    for (const pt of this.state.map) {
      if (filtering && !this._isMatch(pt)) continue;
      visibleMatches++;
      if (dimUnvisited && !visitedSet.has(pt[6])) continue;
      const [px, py] = this._toPixel(pt[4], pt[5], w, h);
      if (px < -5 || px > w + 5 || py < -5 || py > h + 5) continue;
      ctx.fillStyle = this._pointColor(pt);
      ctx.fillRect(px - dotSize / 2, py - dotSize / 2, dotSize, dotSize);
    }
    ctx.globalAlpha = 1;

    $("#mapCount").textContent = filtering
      ? `${fmt(visibleMatches)} matching · ${this.zoom.toFixed(1)}×`
      : `${fmt(visibleMatches)} papers · ${this.zoom.toFixed(1)}×`;

    // Pass 3: Directional warp streaks during mid-flight
    this._drawWarpStreaks(ctx, w, h);

    // Pass 4: Session flight path trail & active wormhole route overlay
    this._drawFlightTrail(ctx, w, h);
    this._drawWormholeRoute(ctx, w, h);

    // Pass 5: Semantic neighbor constellation arcs for the currently open paper
    this._drawNeighborArcs(ctx, w, h);

    // Pass 6: Highlight selected paper star
    if (this.state.paper.selected) {
      const selected = this.state.map.find((p) => p[0] === this.state.paper.selected);
      if (selected) {
        const [sx, sy] = this._toPixel(selected[4], selected[5], w, h);
        ctx.beginPath();
        ctx.arc(sx, sy, 12, 0, Math.PI * 2);
        ctx.fillStyle = `${this._pointColor(selected)}33`;
        ctx.fill();
        ctx.beginPath();
        ctx.arc(sx, sy, 6.5, 0, Math.PI * 2);
        ctx.fillStyle = this._pointColor(selected);
        ctx.fill();
        ctx.strokeStyle = "#ffffff";
        ctx.lineWidth = 2;
        ctx.stroke();
      }
    }

    // Pass 7: Progressive clickable semantic zoom labels
    this._drawSemanticLabels(ctx, w, h);
  }

  _drawWarpStreaks(ctx, w, h) {
    if (!this.warpState) return;
    const { progress, dirX, dirY } = this.warpState;
    if (progress <= 0.14 || progress >= 0.86) return;

    const intensity = Math.sin(((progress - 0.14) / 0.72) * Math.PI);
    ctx.save();
    ctx.strokeStyle = "#d9f6c0";
    ctx.lineWidth = 1.2;
    ctx.globalAlpha = intensity * 0.26;
    for (const seed of WARP_SEEDS) {
      const sx = ((seed.x - dirX * progress * 0.35 + 1) % 1) * w;
      const sy = ((seed.y - dirY * progress * 0.35 + 1) % 1) * h;
      const length = seed.len * (0.6 + intensity * 0.9);
      ctx.beginPath();
      ctx.moveTo(sx, sy);
      ctx.lineTo(sx - dirX * length, sy - dirY * length);
      ctx.stroke();
    }
    ctx.restore();
  }

  _drawFlightTrail(ctx, w, h) {
    const trail = this.state.flight?.trail;
    if (!trail || trail.length < 2) return;
    const byId = this.state.clustersById || {};

    ctx.save();
    for (let i = 1; i < trail.length; i++) {
      const a = byId[trail[i - 1]];
      const b = byId[trail[i]];
      if (!a || !b) continue;
      const [ax, ay] = this._toPixel(a.x, a.y, w, h);
      const [bx, by] = this._toPixel(b.x, b.y, w, h);
      const midX = (ax + bx) / 2;
      const midY = (ay + by) / 2;
      const ctrlX = midX - (by - ay) * 0.1;
      const ctrlY = midY + (bx - ax) * 0.1;

      const recency = 0.22 + (i / trail.length) * 0.5;
      ctx.beginPath();
      ctx.moveTo(ax, ay);
      ctx.quadraticCurveTo(ctrlX, ctrlY, bx, by);
      ctx.strokeStyle = "#66c2ae";
      ctx.globalAlpha = recency;
      ctx.lineWidth = 1.6;
      ctx.setLineDash([5, 4]);
      ctx.stroke();
    }
    ctx.setLineDash([]);

    // Small waypoint markers along the session trail
    for (let i = 0; i < trail.length; i++) {
      const c = byId[trail[i]];
      if (!c) continue;
      const [px, py] = this._toPixel(c.x, c.y, w, h);
      if (px < -10 || px > w + 10 || py < -10 || py > h + 10) continue;
      ctx.beginPath();
      ctx.arc(px, py, i === trail.length - 1 ? 4.8 : 3.2, 0, Math.PI * 2);
      ctx.fillStyle = i === trail.length - 1 ? "#c7ed9a" : "#66c2ae";
      ctx.globalAlpha = 0.85;
      ctx.fill();
    }
    ctx.restore();
  }

  _drawWormholeRoute(ctx, w, h) {
    const wormhole = this.state.flight?.wormhole;
    if (!wormhole || !wormhole.hops || wormhole.hops.length < 2) return;
    const hops = wormhole.hops;
    const activeIdx = wormhole.activeIndex ?? 0;

    ctx.save();
    for (let i = 1; i < hops.length; i++) {
      const prev = hops[i - 1];
      const cur = hops[i];
      const [ax, ay] = this._toPixel(prev.x, prev.y, w, h);
      const [bx, by] = this._toPixel(cur.x, cur.y, w, h);
      const midX = (ax + bx) / 2;
      const midY = (ay + by) / 2;
      const ctrlX = midX - (by - ay) * 0.12;
      const ctrlY = midY + (bx - ax) * 0.12;

      ctx.beginPath();
      ctx.moveTo(ax, ay);
      ctx.quadraticCurveTo(ctrlX, ctrlY, bx, by);
      ctx.strokeStyle = "#c7ed9a";
      ctx.globalAlpha = 0.88;
      ctx.lineWidth = 2.4;
      ctx.stroke();
    }

    ctx.font = "800 9.5px Inter, ui-sans-serif, system-ui";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    for (let i = 0; i < hops.length; i++) {
      const hop = hops[i];
      const [px, py] = this._toPixel(hop.x, hop.y, w, h);
      if (px < -14 || px > w + 14 || py < -14 || py > h + 14) continue;
      const isCurrent = i === activeIdx;
      ctx.beginPath();
      ctx.arc(px, py, isCurrent ? 10 : 8, 0, Math.PI * 2);
      ctx.fillStyle = isCurrent ? "#c7ed9a" : "#122136";
      ctx.globalAlpha = 1;
      ctx.fill();
      ctx.strokeStyle = "#c7ed9a";
      ctx.lineWidth = isCurrent ? 2 : 1.5;
      ctx.stroke();

      ctx.fillStyle = isCurrent ? "#0e1d14" : "#e8f4dd";
      ctx.fillText(String(i + 1), px, py + 0.5);
    }
    ctx.restore();
  }

  _drawNeighborArcs(ctx, w, h) {
    const paper = this.state.currentPaper;
    if (!paper || !paper.same_area?.length || paper.x == null || paper.y == null) return;
    const [sx, sy] = this._toPixel(paper.x, paper.y, w, h);

    for (const nbr of paper.same_area) {
      if (nbr.x == null || nbr.y == null) continue;
      const [tx, ty] = this._toPixel(nbr.x, nbr.y, w, h);
      const midX = (sx + tx) / 2;
      const midY = (sy + ty) / 2;
      const dx = tx - sx;
      const dy = ty - sy;
      const ctrlX = midX - dy * 0.14;
      const ctrlY = midY + dx * 0.14;

      const color = this.state.venueColors[nbr.conference] || "#c7ed9a";
      ctx.save();
      ctx.beginPath();
      ctx.moveTo(sx, sy);
      ctx.quadraticCurveTo(ctrlX, ctrlY, tx, ty);
      ctx.strokeStyle = color;
      ctx.globalAlpha = 0.72;
      ctx.lineWidth = 1.6;
      ctx.setLineDash([4, 3]);
      ctx.stroke();
      ctx.setLineDash([]);

      ctx.beginPath();
      ctx.arc(tx, ty, 4.5, 0, Math.PI * 2);
      ctx.fillStyle = color;
      ctx.globalAlpha = 0.95;
      ctx.fill();
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 1.4;
      ctx.stroke();
      ctx.restore();
    }
  }

  _drawSemanticLabels(ctx, w, h) {
    this.labelHitBoxes = [];
    const hasClusters = this.state.clusters && this.state.clusters.length > 0;
    const showMicroClusters = hasClusters && this.zoom >= 2.2;
    const visitedSet = this.state.flight?.visitedClusters;

    const candidates = [];
    if (showMicroClusters) {
      for (const c of this.state.clusters) {
        if (this.state.paper.category && c.category !== this.state.paper.category) continue;
        candidates.push({
          kind: "cluster",
          id: c.id,
          text: c.label,
          sub: `${c.paper_count}`,
          wx: c.x,
          wy: c.y,
          priority: c.paper_count,
          visited: Boolean(visitedSet && visitedSet.has(c.id)),
        });
      }
    } else {
      const centers = this.state.meta?.category_centers || {};
      for (const [name, [mx, my]] of Object.entries(centers)) {
        if (this.state.paper.category && this.state.paper.category !== name) continue;
        if (name === "Other research") continue;
        candidates.push({
          kind: "category",
          id: name,
          text: name,
          sub: "",
          wx: mx,
          wy: my,
          priority: 1,
          visited: false,
        });
      }
    }

    ctx.font = showMicroClusters
      ? "650 10.5px Inter, ui-sans-serif, system-ui"
      : "700 11px Inter, ui-sans-serif, system-ui";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";

    const placed = [];
    for (const item of candidates) {
      const [px, py] = this._toPixel(item.wx, item.wy, w, h);
      if (px < 24 || px > w - 24 || py < 18 || py > h - 18) continue;

      const prefix = item.kind === "cluster" && item.visited ? "● " : "";
      const labelText = item.sub ? `${prefix}${item.text} · ${item.sub}` : item.text;
      const bw = Math.min(238, ctx.measureText(labelText).width + 18);
      const bh = 22;
      const box = { x: px - bw / 2, y: py - bh / 2, w: bw, h: bh };

      const overlaps = placed.some(
        (other) =>
          box.x < other.x + other.w + 6 &&
          box.x + box.w + 6 > other.x &&
          box.y < other.y + other.h + 4 &&
          box.y + box.h + 4 > other.y
      );
      if (overlaps) continue;
      placed.push(box);

      const isHot =
        this.hoveredLabel &&
        this.hoveredLabel.kind === item.kind &&
        this.hoveredLabel.id === item.id;
      const isActiveCluster =
        item.kind === "cluster" && this.state.paper.clusterId === item.id;

      ctx.fillStyle = isActiveCluster
        ? "#c7ed9ae8"
        : isHot
        ? "#213854ee"
        : "#0d1727cc";
      ctx.strokeStyle = isActiveCluster
        ? "#c7ed9a"
        : isHot
        ? "#c7ed9a99"
        : item.visited
        ? "#66c2ae66"
        : "#ffffff24";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.roundRect(box.x, box.y, box.w, box.h, 6);
      ctx.fill();
      ctx.stroke();

      ctx.fillStyle = isActiveCluster ? "#102016" : isHot ? "#ffffff" : "#dde7ea";
      ctx.fillText(labelText, px, py + 0.5, bw - 10);

      this.labelHitBoxes.push({ ...item, box });
      if (placed.length >= 26) break;
    }
  }

  _hitLabel(px, py) {
    for (let i = this.labelHitBoxes.length - 1; i >= 0; i--) {
      const item = this.labelHitBoxes[i];
      const b = item.box;
      if (px >= b.x && px <= b.x + b.w && py >= b.y && py <= b.y + b.h) {
        return item;
      }
    }
    return null;
  }

  _nearestPoint(px, py) {
    const { w, h } = this._viewportDims();
    if (!w || !h || !this.grid.length) return null;

    const [wx, wy] = this._toWorld(px, py, w, h);
    const radiusWorldX = 14 / (this.zoom * w);
    const radiusWorldY = 14 / (this.zoom * h);

    const minGx = Math.max(0, Math.floor((wx - radiusWorldX) * GRID_SIZE));
    const maxGx = Math.min(GRID_SIZE - 1, Math.floor((wx + radiusWorldX) * GRID_SIZE));
    const minGy = Math.max(0, Math.floor((wy - radiusWorldY) * GRID_SIZE));
    const maxGy = Math.min(GRID_SIZE - 1, Math.floor((wy + radiusWorldY) * GRID_SIZE));

    const filtering = this._hasActiveFilter();
    let best = null;
    let bestDistSq = 121;

    for (let gy = minGy; gy <= maxGy; gy++) {
      for (let gx = minGx; gx <= maxGx; gx++) {
        const bucket = this.grid[gy * GRID_SIZE + gx];
        for (const pt of bucket) {
          if (filtering && !this._isMatch(pt)) continue;
          const [sx, sy] = this._toPixel(pt[4], pt[5], w, h);
          const dx = sx - px;
          const dy = sy - py;
          const distSq = dx * dx + dy * dy;
          if (distSq < bestDistSq) {
            best = pt;
            bestDistSq = distSq;
          }
        }
      }
    }
    return best;
  }

  _currentPinchDistance() {
    const pts = [...this.pointers.values()];
    if (pts.length < 2) return 0;
    return Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y);
  }

  _handleClick(clientX, clientY) {
    const canvas = $("#paperMap");
    const rect = canvas.getBoundingClientRect();
    const px = clientX - rect.left;
    const py = clientY - rect.top;

    const label = this._hitLabel(px, py);
    if (label) {
      if (label.kind === "cluster") {
        this.onSelectCluster(label.id);
      } else {
        this.onSelectCategory(label.id);
      }
      return;
    }

    const point = this._nearestPoint(px, py);
    if (point) {
      this.onSelectPaper(point[0]);
    }
  }

  _onPointerMove(event) {
    const canvas = $("#paperMap");
    const rect = canvas.getBoundingClientRect();

    if (this.pointers.has(event.pointerId)) {
      this.pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
    }

    if (this.pointers.size === 2) {
      const dist = this._currentPinchDistance();
      if (this.pinchDist > 0 && dist > 0) {
        const pts = [...this.pointers.values()];
        const midX = (pts[0].x + pts[1].x) / 2 - rect.left;
        const midY = (pts[0].y + pts[1].y) / 2 - rect.top;
        this.zoomAt(midX, midY, dist / this.pinchDist);
      }
      this.pinchDist = dist;
      this.dragMoved = true;
      return;
    }

    if (this.dragging && this.dragStart) {
      const dx = event.clientX - this.dragStart[0];
      const dy = event.clientY - this.dragStart[1];
      if (Math.hypot(dx, dy) > 2) {
        this.dragMoved = true;
      }
      this.cx -= dx / (this.zoom * rect.width);
      this.cy -= dy / (this.zoom * rect.height);
      this.dragStart = [event.clientX, event.clientY];
      this.render();
      return;
    }

    cancelAnimationFrame(this.moveFrame);
    this.moveFrame = requestAnimationFrame(() => {
      const px = event.clientX - rect.left;
      const py = event.clientY - rect.top;
      const tip = $("#mapTooltip");

      const label = this._hitLabel(px, py);
      const labelChanged =
        label?.kind !== this.hoveredLabel?.kind || label?.id !== this.hoveredLabel?.id;
      this.hoveredLabel = label;
      if (label) {
        canvas.style.cursor = "pointer";
        tip.hidden = true;
        if (labelChanged) this.render();
        return;
      }
      if (labelChanged) this.render();

      const point = this._nearestPoint(px, py);
      this.hoveredPoint = point;
      canvas.style.cursor = point ? "pointer" : "grab";
      if (!point) {
        tip.hidden = true;
        return;
      }
      const cluster = this.state.clustersById?.[point[6]];
      tip.innerHTML = `
        <strong>${esc(point[1])}</strong>
        <span>${esc(point[2])} · ${esc(point[3])}</span>
        ${cluster ? `<small>${esc(cluster.label)}</small>` : ""}
      `;
      tip.style.left = `${Math.max(8, Math.min(rect.width - 255, px + 14))}px`;
      tip.style.top = `${Math.max(8, Math.min(rect.height - 86, py + 12))}px`;
      tip.hidden = false;
    });
  }
}
