/**
 * Application controller: state management, navigation, Observatory camera orchestration,
 * cluster browser, search, and refresh polling.
 */

import { $, $$, api, currentParams, debounce, esc, setRoute, toast } from "./api.js";
import { FlightController } from "./flight.js";
import { PaperMapController } from "./map.js";
import {
  renderClustersView,
  renderMetaChrome,
  renderOverviewHotspots,
  renderPaperDrawer,
  renderPapersList,
  renderQuestionDetail,
  renderQuestionsList,
  updateDrawerSaveButton,
} from "./views.js";

const STORAGE_KEY = "conferenceAtlasSaved";

const state = {
  view: "overview",
  meta: null,
  venues: [],
  venueColors: {},
  clusters: [],
  clustersById: {},
  map: [],
  mapReady: false,
  mapMatches: null,
  paper: {
    q: "",
    conference: "",
    category: "",
    clusterId: null,
    sort: "relevance",
    page: 1,
    total: 0,
    items: [],
    savedOnly: false,
    selected: "",
  },
  clusterView: {
    q: "",
    category: "",
    sort: "size",
  },
  question: {
    q: "",
    category: "",
    status: "",
    page: 1,
    total: 0,
    items: [],
    selected: "",
  },
  saved: new Set(JSON.parse(localStorage.getItem(STORAGE_KEY) || "[]")),
  flight: {
    trail: [],
    visitedClusters: new Set(),
    dimUnvisited: false,
    wormhole: null,
  },
  currentPaper: null,
  refreshTimer: null,
};

const mapController = new PaperMapController(state, {
  onSelectPaper: (paperId) => openPaper(paperId),
  onSelectCategory: (category) => {
    flightController.pauseAutopilot();
    state.paper.category = state.paper.category === category ? "" : category;
    state.paper.clusterId = null;
    state.paper.page = 1;
    flightController.render();
    loadPapers({ fitMap: true });
  },
  onSelectCluster: (clusterId) => {
    flightController.pauseAutopilot();
    selectClusterOnMap(clusterId);
  },
  onManualInteraction: () => flightController.pauseAutopilot(),
});

const flightController = new FlightController(state, mapController, {
  onOrbitCluster: (clusterId) => {
    state.paper.clusterId = clusterId;
    state.paper.category = "";
    state.paper.page = 1;
    if (state.view !== "papers") {
      navigate("papers");
    } else {
      loadPapers({ fitMap: true, useWarp: true });
    }
  },
});

let paperRequest = 0;
let paperDetailRequest = 0;
let questionRequest = 0;
let questionDetailRequest = 0;
let mapRequest = 0;

function paperQueryParams() {
  const params = new URLSearchParams();
  if (state.paper.q) params.set("q", state.paper.q);
  if (state.paper.conference) params.set("conference", state.paper.conference);
  if (state.paper.category) params.set("category", state.paper.category);
  if (state.paper.clusterId !== null) params.set("cluster", String(state.paper.clusterId));
  if (state.paper.savedOnly) params.set("ids", [...state.saved].join(","));
  params.set("sort", state.paper.sort);
  params.set("page", String(state.paper.page));
  return params;
}

function questionQueryParams() {
  const params = new URLSearchParams();
  if (state.question.q) params.set("q", state.question.q);
  if (state.question.category) params.set("category", state.question.category);
  if (state.question.status) params.set("status", state.question.status);
  params.set("page", String(state.question.page));
  return params;
}

function selectClusterOnMap(clusterId) {
  flightController.jumpTo(clusterId);
}

function navigate(view, { route = true, fitMap = false } = {}) {
  if ($("#paperDrawer").classList.contains("open")) {
    closeDrawer();
  }
  state.view = view;
  $$(".view").forEach((el) => el.classList.toggle("active", el.id === `view-${view}`));
  $$(".nav-link").forEach((el) => el.classList.toggle("active", el.dataset.nav === view));
  if (route) setRoute(view);
  scrollTo({ top: 0, behavior: "smooth" });
  if (view === "papers") {
    loadPapers({ fitMap: fitMap || state.paper.clusterId !== null || Boolean(state.paper.category) });
    ensureMap({ fitAfterLoad: fitMap || state.paper.clusterId !== null || Boolean(state.paper.category) });
  }
  if (view === "clusters") {
    renderClustersView(state, selectClusterOnMap);
  }
  if (view === "questions") {
    loadQuestions();
  }
}

async function loadMetaAndClusters() {
  try {
    const [meta, clusterData] = await Promise.all([api("/api/meta"), api("/api/clusters")]);
    state.meta = meta;
    state.venues = meta.venues || [];
    state.venueColors = Object.fromEntries(state.venues.map((v) => [v.key, v.color]));
    state.clusters = clusterData.clusters || [];
    state.clustersById = Object.fromEntries(state.clusters.map((c) => [c.id, c]));

    renderMetaChrome(state, {
      onSelectConference: (conf) => {
        state.paper.conference = conf;
        state.paper.clusterId = null;
        state.paper.page = 1;
        navigate("papers", { fitMap: true });
      },
      onSelectCategory: (category) => {
        state.paper.category = category;
        state.paper.clusterId = null;
        state.paper.page = 1;
        navigate("papers", { fitMap: true });
      },
      onFilterConference: (conf) => {
        state.paper.conference = conf;
        state.paper.page = 1;
        loadPapers();
        mapController.render();
      },
    });
    renderOverviewHotspots(state, selectClusterOnMap);
    mapController.updateLegend();
    flightController.render();
  } catch (error) {
    toast(`Could not load database: ${error.message}`);
  }
}

async function loadPapers({ fitMap = false, useWarp = false } = {}) {
  if (!state.meta) return;
  const token = ++paperRequest;
  $("#paperResults").innerHTML =
    '<div class="loading-skeleton"></div><div class="loading-skeleton"></div><div class="loading-skeleton"></div>';

  if (state.paper.savedOnly && state.saved.size === 0) {
    state.paper.total = 0;
    state.paper.items = [];
    renderCurrentPapers();
    updateMapMatches({ fitMap, useWarp });
    return;
  }

  try {
    const data = await api(`/api/papers?${paperQueryParams()}`);
    if (token !== paperRequest) return;
    state.paper.total = data.total;
    state.paper.items = data.items;
    renderCurrentPapers();
    $("#paperResults").scrollTop = 0;
    updateMapMatches({ fitMap, useWarp });
  } catch (error) {
    if (token === paperRequest) {
      $("#paperResults").innerHTML = `<div class="empty-state"><strong>Search unavailable</strong><p>${esc(error.message)}</p></div>`;
      toast(error.message);
    }
  }
}

function renderCurrentPapers() {
  renderPapersList(state, {
    onFilterConference: (conf) => {
      state.paper.conference = conf;
      state.paper.page = 1;
      loadPapers();
      mapController.render();
    },
    onOpenPaper: openPaper,
    onToggleSave: toggleSave,
  });
}

function toggleSave(id) {
  if (state.saved.has(id)) {
    state.saved.delete(id);
  } else {
    state.saved.add(id);
  }
  localStorage.setItem(STORAGE_KEY, JSON.stringify([...state.saved]));
  $("#savedCount").textContent = state.saved.size;
  toast(state.saved.has(id) ? "Paper saved" : "Paper removed from saved");
  if (state.paper.savedOnly) {
    loadPapers();
  } else {
    renderCurrentPapers();
  }
  if (state.currentPaper?.id === id) {
    updateDrawerSaveButton(state);
  }
}

async function openPaper(id) {
  const token = ++paperDetailRequest;
  state.paper.selected = id;
  if (state.meta && state.paper.items.length) {
    renderCurrentPapers();
  }
  if (state.view === "papers" && state.mapReady) {
    mapController.focusPaper(id);
  }

  $("#drawerContent").innerHTML = '<div class="drawer-inner"><p>Loading paper…</p></div>';
  $("#drawerBackdrop").hidden = false;
  $("#paperDrawer").classList.add("open");
  $("#paperDrawer").setAttribute("aria-hidden", "false");
  document.body.style.overflow = "hidden";

  const url = new URL(location.href);
  url.searchParams.set("paper", id);
  history.replaceState(null, "", url);

  try {
    const paper = await api(`/api/paper?id=${encodeURIComponent(id)}`);
    if (token !== paperDetailRequest) return;
    state.currentPaper = paper;
    flightController.recordPaperVenue(paper.conference);
    mapController.render(); // Illuminates semantic neighbor constellation arcs!
    renderPaperDrawer(paper, state, {
      onClose: closeDrawer,
      onToggleSave: toggleSave,
      onOpenPaper: openPaper,
      onSelectCluster: selectClusterOnMap,
      onOpenQuestion: (qid) => {
        closeDrawer();
        navigate("questions");
        openQuestion(qid);
      },
    });
  } catch (error) {
    $("#drawerContent").innerHTML = `
      <div class="drawer-inner">
        <button class="drawer-close" id="drawerClose">×</button>
        <p>${esc(error.message)}</p>
      </div>
    `;
    $("#drawerClose").onclick = closeDrawer;
  }
}

function closeDrawer() {
  paperDetailRequest++;
  $("#paperDrawer").classList.remove("open");
  $("#paperDrawer").setAttribute("aria-hidden", "true");
  $("#drawerBackdrop").hidden = true;
  document.body.style.overflow = "";
  state.currentPaper = null;
  mapController.render();
  const url = new URL(location.href);
  url.searchParams.delete("paper");
  history.replaceState(null, "", url);
}

async function loadQuestions() {
  if (!state.meta) return;
  const token = ++questionRequest;
  $("#questionResults").innerHTML =
    '<div class="loading-skeleton"></div><div class="loading-skeleton"></div><div class="loading-skeleton"></div>';
  try {
    const data = await api(`/api/questions?${questionQueryParams()}`);
    if (token !== questionRequest) return;
    state.question.total = data.total;
    state.question.items = data.items;
    renderQuestionsList(state, openQuestion);
    $("#questionResults").scrollTop = 0;
  } catch (error) {
    if (token === questionRequest) {
      $("#questionResults").innerHTML = `<div class="empty-state"><strong>Could not load questions</strong><p>${esc(error.message)}</p></div>`;
    }
  }
}

async function openQuestion(id) {
  const token = ++questionDetailRequest;
  state.question.selected = id;
  renderQuestionsList(state, openQuestion);
  $("#questionDetail").innerHTML = '<div class="empty-detail">Loading question…</div>';

  const url = new URL(location.href);
  url.searchParams.set("question", id);
  history.replaceState(null, "", url);

  try {
    const question = await api(`/api/question?id=${encodeURIComponent(id)}`);
    if (token !== questionDetailRequest) return;
    renderQuestionDetail(question, openPaper);
  } catch (error) {
    $("#questionDetail").innerHTML = `<div class="empty-detail">${esc(error.message)}</div>`;
  }
}

async function ensureMap({ fitAfterLoad = false } = {}) {
  if (state.mapReady) {
    mapController.resize();
    if (fitAfterLoad) mapController.fitActiveFilter();
    return;
  }
  try {
    const data = await api("/api/map");
    state.map = data.points;
    state.mapReady = true;
    mapController.rebuildSpatialIndex();
    mapController.resize();
    updateMapMatches({ fitMap: fitAfterLoad });
  } catch (error) {
    $("#mapCount").textContent = "Map unavailable";
    toast(error.message);
  }
}

async function updateMapMatches({ fitMap = false, useWarp = false } = {}) {
  if (!state.mapReady) return;
  const token = ++mapRequest;
  const params = paperQueryParams();
  params.delete("page");
  params.delete("sort");

  if (state.paper.savedOnly && state.saved.size === 0) {
    state.mapMatches = new Set();
    mapController.render();
    return;
  }
  if (!state.paper.q && !state.paper.savedOnly) {
    state.mapMatches = null;
    mapController.render();
    if (fitMap) mapController.fitActiveFilter({ useWarp });
    return;
  }
  try {
    const data = await api(`/api/map-ids?${params}`);
    if (token !== mapRequest) return;
    state.mapMatches = new Set(data.ids);
    mapController.render();
    if (fitMap) mapController.fitActiveFilter({ useWarp });
  } catch {
    state.mapMatches = null;
    mapController.render();
  }
}

async function triggerRefresh() {
  const button = $("#refreshBtn");
  const statusEl = $("#refreshStatus");
  button.disabled = true;
  statusEl.textContent = "Refreshing source feeds and rebuilding the index…";

  try {
    await api("/api/refresh", { method: "POST" });
    clearInterval(state.refreshTimer);
    state.refreshTimer = setInterval(async () => {
      try {
        const status = await api("/api/refresh");
        if (status.running) return;
        clearInterval(state.refreshTimer);
        button.disabled = false;
        if (status.last_error) {
          statusEl.textContent = `Refresh failed: ${status.last_error}`;
          return;
        }
        statusEl.textContent = "Source data refreshed. Loading the new index…";
        state.mapReady = false;
        state.map = [];
        state.mapMatches = null;
        await loadMetaAndClusters();
        if (state.view === "papers") {
          loadPapers();
          ensureMap();
        }
        if (state.view === "clusters") {
          renderClustersView(state, selectClusterOnMap);
        }
        if (state.view === "questions") {
          loadQuestions();
        }
        statusEl.textContent = status.last_output || "Updated successfully.";
        toast("Conference data refreshed");
      } catch (error) {
        clearInterval(state.refreshTimer);
        button.disabled = false;
        statusEl.textContent = error.message;
      }
    }, 2000);
  } catch (error) {
    button.disabled = false;
    statusEl.textContent = error.message;
  }
}

function bindEvents() {
  $$(".nav-link").forEach((el) => {
    el.onclick = () => navigate(el.dataset.nav);
  });
  $("#headerExplore").onclick = $("#heroExplore").onclick = () => navigate("papers");
  $("#heroClusters").onclick = $("#openAllClusters").onclick = () => navigate("clusters");
  $("#heroQuestions").onclick = $("#spotlightAction").onclick = () => navigate("questions");

  $("#paperSearch").addEventListener(
    "input",
    debounce((event) => {
      state.paper.q = event.target.value.trim();
      state.paper.page = 1;
      loadPapers({ fitMap: Boolean(state.paper.q) });
    })
  );

  $("#paperCategory").onchange = (event) => {
    state.paper.category = event.target.value;
    state.paper.clusterId = null;
    state.paper.page = 1;
    loadPapers({ fitMap: true });
  };

  $("#paperSort").onchange = (event) => {
    state.paper.sort = event.target.value;
    state.paper.page = 1;
    loadPapers();
  };

  $("#clearClusterBtn").onclick = () => {
    flightController.pauseAutopilot();
    state.paper.clusterId = null;
    state.paper.page = 1;
    flightController.render();
    loadPapers({ fitMap: true });
  };

  $("#savedFilter").onclick = () => {
    state.paper.savedOnly = !state.paper.savedOnly;
    state.paper.page = 1;
    loadPapers({ fitMap: state.paper.savedOnly });
  };

  $("#paperPrev").onclick = () => {
    state.paper.page--;
    loadPapers();
    $("#paperResults").scrollTop = 0;
  };
  $("#paperNext").onclick = () => {
    state.paper.page++;
    loadPapers();
    $("#paperResults").scrollTop = 0;
  };

  $("#exportBtn").onclick = () => {
    const params = paperQueryParams();
    params.delete("page");
    params.delete("sort");
    location.href = `/api/export.csv?${params}`;
  };

  // Clusters browser controls
  $("#clusterSearch").addEventListener(
    "input",
    debounce((event) => {
      state.clusterView.q = event.target.value.trim();
      renderClustersView(state, selectClusterOnMap);
    }, 140)
  );
  $("#clusterCategory").onchange = (event) => {
    state.clusterView.category = event.target.value;
    renderClustersView(state, selectClusterOnMap);
  };
  $$("[data-cluster-sort]").forEach((btn) => {
    btn.onclick = () => {
      state.clusterView.sort = btn.dataset.clusterSort;
      $$("[data-cluster-sort]").forEach((el) =>
        el.classList.toggle("active", el.dataset.clusterSort === state.clusterView.sort)
      );
      renderClustersView(state, selectClusterOnMap);
    };
  });

  // Questions browser controls
  $("#questionSearch").addEventListener(
    "input",
    debounce((event) => {
      state.question.q = event.target.value.trim();
      state.question.page = 1;
      loadQuestions();
    })
  );
  $("#questionCategory").onchange = (event) => {
    state.question.category = event.target.value;
    state.question.page = 1;
    loadQuestions();
  };
  $("#questionStatus").onchange = (event) => {
    state.question.status = event.target.value;
    state.question.page = 1;
    loadQuestions();
  };
  $("#questionPrev").onclick = () => {
    state.question.page--;
    loadQuestions();
    $("#questionResults").scrollTop = 0;
  };
  $("#questionNext").onclick = () => {
    state.question.page++;
    loadQuestions();
    $("#questionResults").scrollTop = 0;
  };

  $("#refreshBtn").onclick = triggerRefresh;
  $("#drawerBackdrop").onclick = closeDrawer;

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && $("#paperDrawer").classList.contains("open")) {
      closeDrawer();
      return;
    }
    if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) {
      return;
    }
    if (event.key === "/") {
      event.preventDefault();
      if (state.view === "clusters") {
        $("#clusterSearch").focus();
      } else if (state.view === "questions") {
        $("#questionSearch").focus();
      } else {
        navigate("papers");
        $("#paperSearch").focus();
      }
      return;
    }
    // Space Flight keyboard controls on Observatory view
    if (state.view === "papers" && state.clusters.length > 0 && !event.metaKey && !event.ctrlKey && !event.altKey) {
      const k = event.key.toLowerCase();
      if (k === "j") {
        event.preventDefault();
        flightController.pauseAutopilot();
        flightController.jumpNearestUnvisited();
      } else if (k === "r") {
        event.preventDefault();
        flightController.pauseAutopilot();
        flightController.jumpRandom();
      } else if (event.key === "[") {
        event.preventDefault();
        flightController.back();
      } else if (event.key === "]") {
        event.preventDefault();
        flightController.forward();
      } else if (k === "p") {
        event.preventDefault();
        flightController.toggleAutopilot();
      }
    }
  });

  mapController.bind();
}

async function init() {
  bindEvents();
  await loadMetaAndClusters();
  const params = currentParams();
  const view = params.get("view");
  navigate(
    ["overview", "papers", "clusters", "questions", "about"].includes(view) ? view : "overview",
    { route: false }
  );
  const paperId = params.get("paper");
  const questionId = params.get("question");
  if (paperId) openPaper(paperId);
  if (questionId) {
    navigate("questions", { route: false });
    openQuestion(questionId);
  }
}

init();
