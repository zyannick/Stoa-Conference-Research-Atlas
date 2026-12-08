/**
 * Space Flight Mode controller:
 * - Collapsible Flight Deck HUD inside the Observatory map frame
 * - Nearby semantic jump gates, Jump (J), Random (R), Back ([), Forward (])
 * - Shortest-path bridge planner via GET /api/clusters/path?from=A&to=B
 * - Local Star Chart persistence (visited clusters/venues + Dim unvisited toggle)
 * - Play/Pause Autopilot tour (P) with automatic pause on manual map interaction
 */

import { $, $$, api, esc, fmt, toast } from "./api.js";

const CHART_STORAGE_KEY = "conferenceAtlasFlightChart";
const AUTOPILOT_INTERVAL_MS = 6000;

function loadChart() {
  try {
    const raw = JSON.parse(localStorage.getItem(CHART_STORAGE_KEY) || "{}");
    return {
      visitedClusters: new Set(Array.isArray(raw.visitedClusters) ? raw.visitedClusters : []),
      visitedVenues: new Set(Array.isArray(raw.visitedVenues) ? raw.visitedVenues : []),
    };
  } catch {
    return { visitedClusters: new Set(), visitedVenues: new Set() };
  }
}

export class FlightController {
  constructor(state, mapController, { onOrbitCluster }) {
    this.state = state;
    this.mapController = mapController;
    this.onOrbitCluster = onOrbitCluster;

    const saved = loadChart();
    this.state.flight.visitedClusters = saved.visitedClusters;
    this.visitedVenues = saved.visitedVenues;

    this.collapsed = window.innerWidth <= 760;
    this.routeOpen = false;
    this.routeFromId = null;
    this.routeToId = null;

    this.history = [];
    this.historyIndex = -1;

    this.autopilotTimer = null;
    this.autopilotMode = "hotspots"; // 'hotspots' | 'unvisited' | 'route'
    this.autopilotQueue = [];
    this.autopilotStep = 0;
  }

  _persistChart() {
    try {
      localStorage.setItem(
        CHART_STORAGE_KEY,
        JSON.stringify({
          visitedClusters: [...this.state.flight.visitedClusters],
          visitedVenues: [...this.visitedVenues],
        })
      );
    } catch {
      // Ignore storage quota errors in restricted browsing modes
    }
  }

  recordPaperVenue(conference) {
    if (!conference || this.visitedVenues.has(conference)) return;
    this.visitedVenues.add(conference);
    this._persistChart();
    this.render();
  }

  onClusterSelected(clusterId, { recordHistory = true } = {}) {
    if (clusterId === null || clusterId === undefined) {
      this.render();
      return;
    }
    this.state.flight.visitedClusters.add(clusterId);
    this._persistChart();

    const trail = this.state.flight.trail;
    if (trail[trail.length - 1] !== clusterId) {
      trail.push(clusterId);
    }

    if (recordHistory) {
      if (this.history[this.historyIndex] !== clusterId) {
        this.history = this.history.slice(0, this.historyIndex + 1);
        this.history.push(clusterId);
        this.historyIndex = this.history.length - 1;
      }
    }

    // Keep wormhole active hop index in sync if the user jumped onto a route waypoint
    const wormhole = this.state.flight.wormhole;
    if (wormhole?.hops) {
      const idx = wormhole.hops.findIndex((h) => h.id === clusterId);
      if (idx !== -1) {
        wormhole.activeIndex = idx;
      }
    }

    this.render();
  }

  jumpTo(clusterId, { recordHistory = true } = {}) {
    if (!this.state.clustersById?.[clusterId]) return;
    this.onClusterSelected(clusterId, { recordHistory });
    this.onOrbitCluster(clusterId);
  }

  back() {
    if (this.historyIndex <= 0) return;
    this.pauseAutopilot();
    this.historyIndex -= 1;
    this.jumpTo(this.history[this.historyIndex], { recordHistory: false });
  }

  forward() {
    if (this.historyIndex >= this.history.length - 1) return;
    this.pauseAutopilot();
    this.historyIndex += 1;
    this.jumpTo(this.history[this.historyIndex], { recordHistory: false });
  }

  jumpNearestUnvisited() {
    const clusters = this.state.clusters || [];
    if (!clusters.length) return;
    const visited = this.state.flight.visitedClusters;
    const currentId = this.state.paper.clusterId;
    const current = currentId !== null ? this.state.clustersById[currentId] : null;

    if (current?.neighbors?.length) {
      const nextUnvisited = current.neighbors.find((n) => !visited.has(n.id));
      if (nextUnvisited) {
        this.jumpTo(nextUnvisited.id);
        return;
      }
    }

    // Fallback: closest unvisited cluster by map distance, or top hotspot if none yet
    const unvisited = clusters.filter((c) => !visited.has(c.id));
    if (unvisited.length) {
      if (current) {
        unvisited.sort(
          (a, b) =>
            Math.hypot(a.x - current.x, a.y - current.y) -
            Math.hypot(b.x - current.x, b.y - current.y)
        );
      }
      this.jumpTo(unvisited[0].id);
      return;
    }

    // Every cluster visited: hop to strongest direct neighbor
    if (current?.neighbors?.length) {
      this.jumpTo(current.neighbors[0].id);
    } else {
      this.jumpTo(clusters[0].id);
    }
  }

  jumpRandom() {
    const clusters = this.state.clusters || [];
    if (!clusters.length) return;
    const visited = this.state.flight.visitedClusters;
    const pool = clusters.filter((c) => !visited.has(c.id) && c.id !== this.state.paper.clusterId);
    const candidates = pool.length ? pool : clusters.filter((c) => c.id !== this.state.paper.clusterId);
    if (!candidates.length) return;
    const pick = candidates[Math.floor(Math.random() * candidates.length)];
    this.jumpTo(pick.id);
  }

  async findBridge(fromId, toId) {
    if (fromId === null || toId === null || Number.isNaN(fromId) || Number.isNaN(toId)) {
      toast("Pick both origin and destination clusters");
      return;
    }
    try {
      const route = await api(`/api/clusters/path?from=${fromId}&to=${toId}`);
      this.state.flight.wormhole = {
        ...route,
        activeIndex: 0,
      };
      this.routeFromId = fromId;
      this.routeToId = toId;
      this.jumpTo(route.hops[0].id);
      toast(
        route.total_hops === 0
          ? "Origin and destination are the same cluster"
          : `Found ${route.total_hops}-hop bridge (${Math.round(route.avg_similarity * 100)}% avg match)`
      );
    } catch (error) {
      toast(`Could not compute bridge: ${error.message}`);
    }
  }

  clearWormhole() {
    this.state.flight.wormhole = null;
    this.mapController.render();
    this.render();
  }

  toggleDimUnvisited() {
    this.state.flight.dimUnvisited = !this.state.flight.dimUnvisited;
    this.mapController.render();
    this.render();
  }

  toggleAutopilot(modeOverride = null) {
    if (this.autopilotTimer) {
      this.pauseAutopilot();
      return;
    }
    if (modeOverride) {
      this.autopilotMode = modeOverride;
    }
    const queue = this._buildAutopilotQueue();
    if (!queue.length) {
      toast("No clusters available for tour");
      return;
    }
    this.autopilotQueue = queue;
    this.autopilotStep = 0;

    // Jump to first stop immediately, then advance every 6s
    this.jumpTo(this.autopilotQueue[this.autopilotStep]);
    this.autopilotTimer = setInterval(() => {
      this.autopilotStep = (this.autopilotStep + 1) % this.autopilotQueue.length;
      this.jumpTo(this.autopilotQueue[this.autopilotStep]);
    }, AUTOPILOT_INTERVAL_MS);
    this.render();
  }

  pauseAutopilot() {
    if (!this.autopilotTimer) return;
    clearInterval(this.autopilotTimer);
    this.autopilotTimer = null;
    this.render();
  }

  _buildAutopilotQueue() {
    const clusters = this.state.clusters || [];
    if (this.autopilotMode === "route" && this.state.flight.wormhole?.hops?.length) {
      return this.state.flight.wormhole.hops.map((h) => h.id);
    }
    if (this.autopilotMode === "unvisited") {
      const visited = this.state.flight.visitedClusters;
      const unvisited = clusters.filter((c) => !visited.has(c.id));
      return (unvisited.length ? unvisited : clusters).slice(0, 20).map((c) => c.id);
    }
    // Default: top 10 cross-venue hotspots (>= 50 papers)
    return [...clusters]
      .filter((c) => c.paper_count >= 50)
      .sort((a, b) => b.convergence - a.convergence || b.paper_count - a.paper_count)
      .slice(0, 10)
      .map((c) => c.id);
  }

  render() {
    const host = $("#flightDeck");
    if (!host) return;
    const clusters = this.state.clusters || [];
    if (!clusters.length) {
      host.hidden = true;
      return;
    }
    host.hidden = false;

    const visitedCount = this.state.flight.visitedClusters.size;
    const totalCount = clusters.length;
    const currentId = this.state.paper.clusterId;
    const current = currentId !== null ? this.state.clustersById[currentId] : null;
    const isPlaying = Boolean(this.autopilotTimer);
    const wormhole = this.state.flight.wormhole;

    if (this.collapsed) {
      host.className = "flight-deck collapsed";
      host.innerHTML = `
        <button type="button" class="fd-pill-toggle" id="fdExpandBtn">
          <span class="fd-dot ${isPlaying ? "playing" : ""}"></span>
          Flight Deck · ${visitedCount}/${totalCount}
          <span aria-hidden="true">▴</span>
        </button>
      `;
      $("#fdExpandBtn").onclick = () => {
        this.collapsed = false;
        this.render();
      };
      return;
    }

    host.className = "flight-deck";

    const spectralBar = current
      ? this.state.venues
          .map((v) => {
            const cnt = current.venue_counts?.[v.key] || 0;
            if (!cnt) return "";
            const pct = ((cnt / Math.max(1, current.paper_count)) * 100).toFixed(1);
            return `<i style="width:${pct}%;background:${esc(this.state.venueColors[v.key])}" title="${esc(v.key)}: ${fmt(cnt)}"></i>`;
          })
          .join("")
      : "";

    const gatesHtml = current?.neighbors?.length
      ? current.neighbors
          .slice(0, 4)
          .map((nbr) => {
            const seen = this.state.flight.visitedClusters.has(nbr.id);
            return `
              <button type="button" class="fd-gate" data-fd-jump="${nbr.id}">
                <span class="fd-gate-dot ${seen ? "seen" : ""}"></span>
                <span class="fd-gate-label">${esc(nbr.label)}</span>
                <span class="fd-gate-sim">${Math.round(nbr.similarity * 100)}%</span>
              </button>
            `;
          })
          .join("")
      : `<div class="fd-empty-hint">Click any cluster label, or press <kbd>J</kbd> / <kbd>R</kbd> to start jumping.</div>`;

    const sortedOptions = [...clusters]
      .sort((a, b) => a.label.localeCompare(b.label))
      .map((c) => `<option value="${c.id}">${esc(c.label)} (${c.paper_count})</option>`)
      .join("");

    const defaultFrom = this.routeFromId ?? currentId ?? clusters[0].id;
    const defaultTo = this.routeToId ?? (clusters[1]?.id ?? clusters[0].id);

    const routePanelHtml = this.routeOpen
      ? `
        <div class="fd-route-box">
          <div class="fd-route-inputs">
            <select id="fdFromSelect" aria-label="Origin cluster">${sortedOptions}</select>
            <span class="fd-route-arrow">→</span>
            <select id="fdToSelect" aria-label="Destination cluster">${sortedOptions}</select>
            <button type="button" class="fd-mini-btn accent" id="fdFindRouteBtn">Bridge</button>
          </div>
          ${
            wormhole?.hops?.length
              ? `
                <div class="fd-hops-head">
                  <span>${wormhole.total_hops} hops · ${Math.round(wormhole.avg_similarity * 100)}% avg</span>
                  <div class="fd-hops-actions">
                    <button type="button" class="fd-link-btn" id="fdFlyRouteBtn">Fly route</button>
                    <button type="button" class="fd-link-btn" id="fdClearRouteBtn">Clear</button>
                  </div>
                </div>
                <div class="fd-hops">
                  ${wormhole.hops
                    .map(
                      (hop, idx) => `
                        <button type="button" class="fd-hop ${idx === wormhole.activeIndex ? "active" : ""}" data-fd-hop="${hop.id}">
                          <b>${idx + 1}</b> ${esc(hop.label)}
                        </button>
                      `
                    )
                    .join("")}
                </div>
              `
              : ""
          }
        </div>
      `
      : "";

    host.innerHTML = `
      <div class="fd-head">
        <div class="fd-title">
          <span class="fd-dot ${isPlaying ? "playing" : ""}"></span>
          <span>FLIGHT DECK</span>
          <span class="fd-progress">${visitedCount}/${totalCount} visited</span>
        </div>
        <div class="fd-head-actions">
          <button type="button" class="fd-icon-btn ${this.state.flight.dimUnvisited ? "active" : ""}" id="fdDimBtn" title="Dim unvisited clusters">Dim unvisited</button>
          <button type="button" class="fd-icon-btn ${this.routeOpen || wormhole ? "active" : ""}" id="fdRouteToggleBtn" title="Find shortest path between two clusters">Path</button>
          <button type="button" class="fd-icon-btn" id="fdCollapseBtn" aria-label="Collapse Flight Deck" title="Collapse">▾</button>
        </div>
      </div>

      ${
        current
          ? `
            <div class="fd-orbit">
              <div class="fd-orbit-row">
                <strong>${esc(current.label)}</strong>
                <span>${fmt(current.paper_count)} papers · ${Math.round(current.convergence * 100)}%</span>
              </div>
              <div class="spectral-bar">${spectralBar}</div>
            </div>
          `
          : ""
      }

      <div class="fd-gates">${gatesHtml}</div>

      ${routePanelHtml}

      <div class="fd-controls">
        <button type="button" class="fd-btn" id="fdBackBtn" ${this.historyIndex <= 0 ? "disabled" : ""} title="Previous cluster ([)">←</button>
        <button type="button" class="fd-btn" id="fdFwdBtn" ${this.historyIndex >= this.history.length - 1 ? "disabled" : ""} title="Next cluster (])">→</button>
        <button type="button" class="fd-btn accent" id="fdJumpBtn" title="Jump to nearest unvisited (J)">Jump <kbd>J</kbd></button>
        <button type="button" class="fd-btn" id="fdRandBtn" title="Random unvisited cluster (R)">Random <kbd>R</kbd></button>
        <button type="button" class="fd-btn ${isPlaying ? "playing" : ""}" id="fdPlayBtn" title="Toggle Autopilot tour (P)">${isPlaying ? "❚❚ Pause" : "▶ Tour"}</button>
      </div>
    `;

    $("#fdCollapseBtn").onclick = () => {
      this.collapsed = true;
      this.render();
    };
    $("#fdDimBtn").onclick = () => this.toggleDimUnvisited();
    $("#fdRouteToggleBtn").onclick = () => {
      this.routeOpen = !this.routeOpen;
      this.render();
    };
    $("#fdBackBtn").onclick = () => this.back();
    $("#fdFwdBtn").onclick = () => this.forward();
    $("#fdJumpBtn").onclick = () => {
      this.pauseAutopilot();
      this.jumpNearestUnvisited();
    };
    $("#fdRandBtn").onclick = () => {
      this.pauseAutopilot();
      this.jumpRandom();
    };
    $("#fdPlayBtn").onclick = () => this.toggleAutopilot();

    $$("[data-fd-jump]").forEach((btn) => {
      btn.onclick = () => {
        this.pauseAutopilot();
        this.jumpTo(Number(btn.dataset.fdJump));
      };
    });

    if (this.routeOpen) {
      const fromEl = $("#fdFromSelect");
      const toEl = $("#fdToSelect");
      fromEl.value = String(defaultFrom);
      toEl.value = String(defaultTo);
      $("#fdFindRouteBtn").onclick = () => {
        this.pauseAutopilot();
        this.findBridge(Number(fromEl.value), Number(toEl.value));
      };
      const flyBtn = $("#fdFlyRouteBtn");
      if (flyBtn) {
        flyBtn.onclick = () => {
          this.pauseAutopilot();
          this.toggleAutopilot("route");
        };
      }
      const clearBtn = $("#fdClearRouteBtn");
      if (clearBtn) {
        clearBtn.onclick = () => {
          this.pauseAutopilot();
          this.clearWormhole();
        };
      }
      $$("[data-fd-hop]").forEach((btn) => {
        btn.onclick = () => {
          this.pauseAutopilot();
          this.jumpTo(Number(btn.dataset.fdHop));
        };
      });
    }
  }
}
