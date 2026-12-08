/**
 * Rendering functions for Overview, Observatory Papers, Cross-Conference Clusters,
 * Paper Detail Drawer (with BibTeX & semantic neighbor arcs), and Questions.
 */

import {
  $,
  $$,
  confClass,
  esc,
  fmt,
  highlightText,
  matchHint,
  safeUrl,
  toast,
} from "./api.js";

const NUMBER_WORDS = ["ZERO", "ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX"];

export function renderMetaChrome(state, handlers) {
  const { meta, venues, venueColors } = state;
  $("#heroTotal").textContent = fmt(meta.total);
  $("#questionCount").textContent = fmt(meta.questions);
  $("#overviewClusterCount").textContent = fmt(meta.clusters || 0);

  const hasQuestions = (meta.questions || 0) > 0;
  for (const selector of ["#navQuestions", "#heroQuestions", "#questionBanner"]) {
    const el = $(selector);
    if (el) el.hidden = !hasQuestions;
  }

  const venueWord = NUMBER_WORDS[venues.length] || String(venues.length);
  $("#heroVenueCount").textContent = `${venueWord} VENUES`;
  $("#footerVenues").textContent = venues.map((v) => v.key).join(" · ");

  const layoutBadge = $("#mapLayoutBadge");
  const heroLayout = $("#heroLayoutMode");
  if (meta.layout) {
    const { method, model } = meta.layout;
    if (method === "neural-umap") {
      if (layoutBadge) layoutBadge.textContent = `SEMANTIC UMAP · ${model}`;
      if (heroLayout) heroLayout.textContent = `Neural UMAP (${model})`;
    } else if (method === "tfidf-umap") {
      if (layoutBadge) layoutBadge.textContent = `TF-IDF + SVD UMAP · ${model}`;
      if (heroLayout) heroLayout.textContent = `TF-IDF + SVD UMAP`;
    } else {
      if (layoutBadge) layoutBadge.textContent = "AREA CLUSTER MAP";
      if (heroLayout) heroLayout.textContent = "Local SQLite index";
    }
  }

  if (meta.updated_at) {
    const formattedDate = new Date(meta.updated_at).toLocaleDateString(undefined, {
      day: "numeric",
      month: "short",
      year: "numeric",
    });
    $("#heroUpdated").textContent = `Indexed ${formattedDate}`;
  }

  const legendHtml = venues
    .map(
      (v) =>
        `<span><i class="legend-dot" style="background:${esc(v.color)}"></i>${esc(v.key)}</span>`
    )
    .join("");
  $("#chartLegend").innerHTML = legendHtml;
  $("#mapLegend").innerHTML = legendHtml;

  renderConferenceCards(state, handlers.onSelectConference);
  renderTopicChart(state, handlers.onSelectCategory, venueColors);
  renderConferenceTabs(state, handlers.onFilterConference);
  populateCategories(state);
}

export function renderConferenceCards(state, onSelectConference) {
  const byKey = Object.fromEntries(state.venues.map((v) => [v.key, v]));
  $("#conferenceCards").innerHTML = state.meta.counts
    .map((row, index) => {
      const spec = byKey[row.conference] || {
        display_name: `${row.conference} 2026`,
        color: "#66c2ae",
        description: "Accepted conference papers",
      };
      return `
        <button class="conference-card" style="--accent:${esc(spec.color)}" data-conf-card="${esc(row.conference)}">
          <div class="card-top">
            <span>0${index + 1} / CONFERENCE</span>
            <span class="card-arrow">↗</span>
          </div>
          <h3>${esc(spec.display_name)}</h3>
          <b>${fmt(row.count)}</b>
          <p>${esc(spec.description)}</p>
        </button>
      `;
    })
    .join("");

  $$("[data-conf-card]").forEach((el) => {
    el.addEventListener("click", () => onSelectConference(el.dataset.confCard));
  });
}

export function renderTopicChart(state, onSelectCategory, venueColors) {
  const grouped = {};
  for (const row of state.meta.matrix) {
    grouped[row.category] ??= {};
    grouped[row.category][row.conference] = row.count;
  }
  const venueOrder = state.venues.map((v) => v.key);
  const rows = Object.entries(grouped)
    .map(([category, counts]) => ({
      category,
      counts,
      total: Object.values(counts).reduce((acc, value) => acc + value, 0),
    }))
    .sort((a, b) => b.total - a.total)
    .slice(0, 7);

  const maxTotal = rows[0]?.total || 1;
  $("#topicChart").innerHTML = rows
    .map(
      (row) => `
        <button class="topic-row" data-chart-category="${esc(row.category)}" title="Fly to ${esc(row.category)}">
          <span class="topic-name">${esc(row.category)}</span>
          <span class="topic-bar">
            ${venueOrder
              .map(
                (conf) =>
                  `<i style="width:${(((row.counts[conf] || 0) / maxTotal) * 100).toFixed(2)}%;background:${esc(venueColors[conf] || "#999")}"></i>`
              )
              .join("")}
          </span>
          <span class="topic-total">${fmt(row.total)}</span>
        </button>
      `
    )
    .join("");

  $$("[data-chart-category]").forEach((el) => {
    el.addEventListener("click", () => onSelectCategory(el.dataset.chartCategory));
  });
}

function spectralBarHtml(venueCounts, total, venues, venueColors) {
  const denom = Math.max(1, total);
  return venues
    .map((v) => {
      const count = venueCounts[v.key] || 0;
      if (!count) return "";
      const pct = ((count / denom) * 100).toFixed(1);
      return `<i style="width:${pct}%;background:${esc(venueColors[v.key])}" title="${esc(v.key)}: ${fmt(count)} (${pct}%)"></i>`;
    })
    .join("");
}

export function renderOverviewHotspots(state, onSelectCluster) {
  const container = $("#hotspotList");
  if (!container) return;
  if (!state.clusters.length) {
    container.innerHTML = `<p class="chart-caption">Build with <code>--layout neural-umap</code> or <code>--layout tfidf-umap</code> to discover cross-conference hotspots.</p>`;
    return;
  }

  // Pick clusters with meaningful size (>= 40 papers) and highest cross-venue convergence
  const hotspots = [...state.clusters]
    .filter((c) => c.paper_count >= 40)
    .sort((a, b) => b.convergence - a.convergence || b.paper_count - a.paper_count)
    .slice(0, 5);

  container.innerHTML = hotspots
    .map(
      (c) => `
        <button class="hotspot-item" data-hotspot-cluster="${c.id}">
          <div class="hotspot-top">
            <strong>${esc(c.label)}</strong>
            <span class="convergence-tag">${Math.round(c.convergence * 100)}% cross-venue</span>
          </div>
          <div class="spectral-bar">
            ${spectralBarHtml(c.venue_counts, c.paper_count, state.venues, state.venueColors)}
          </div>
          <div class="hotspot-meta">
            <span>${esc(c.category)}</span>
            <span>${fmt(c.paper_count)} papers ↗</span>
          </div>
        </button>
      `
    )
    .join("");

  $$("[data-hotspot-cluster]").forEach((el) => {
    el.addEventListener("click", () => onSelectCluster(Number(el.dataset.hotspotCluster)));
  });
}

export function renderClustersView(state, onSelectCluster) {
  const grid = $("#clustersGrid");
  if (!grid) return;

  const { q, category, sort } = state.clusterView;
  const queryLower = q.toLowerCase();

  let items = state.clusters.filter((c) => {
    if (category && c.category !== category) return false;
    if (queryLower) {
      const hay = `${c.label} ${c.keywords} ${c.category}`.toLowerCase();
      if (!hay.includes(queryLower)) return false;
    }
    return true;
  });

  if (sort === "convergence") {
    items = [...items].sort((a, b) => b.convergence - a.convergence || b.paper_count - a.paper_count);
  } else if (sort === "exclusive") {
    items = [...items].sort((a, b) => a.convergence - b.convergence || b.paper_count - a.paper_count);
  } else {
    items = [...items].sort((a, b) => b.paper_count - a.paper_count);
  }

  $("#clustersTotal").textContent = fmt(items.length);

  if (!items.length) {
    grid.innerHTML = `
      <div class="empty-state" style="grid-column:1/-1">
        <strong>No matching clusters</strong>
        <p>${state.clusters.length ? "Try a broader keyword or clear the area filter." : "Build the index with --layout neural-umap or --layout tfidf-umap to enable micro-clusters."}</p>
      </div>
    `;
    return;
  }

  grid.innerHTML = items
    .map((c) => {
      const topVenueEntry = Object.entries(c.venue_counts).sort((a, b) => b[1] - a[1])[0];
      const topVenue = topVenueEntry ? topVenueEntry[0] : "";
      const topShare = topVenueEntry ? Math.round((topVenueEntry[1] / Math.max(1, c.paper_count)) * 100) : 0;
      const badgeLabel =
        c.convergence >= 0.82
          ? `${Math.round(c.convergence * 100)}% hotspot`
          : `${topShare}% ${topVenue}`;
      const badgeClass = c.convergence >= 0.82 ? "hotspot" : "frontier";

      return `
        <article class="cluster-card">
          <div class="cluster-card-top">
            <span class="cluster-area-tag">${esc(c.category)}</span>
            <span class="cluster-badge ${badgeClass}">${esc(badgeLabel)}</span>
          </div>
          <h3>${esc(c.label)}</h3>
          <p class="cluster-keywords">${esc(c.keywords)}</p>
          <div class="spectral-bar">
            ${spectralBarHtml(c.venue_counts, c.paper_count, state.venues, state.venueColors)}
          </div>
          <div class="cluster-venue-breakdown">
            ${state.venues
              .map((v) => {
                const cnt = c.venue_counts[v.key] || 0;
                return cnt
                  ? `<span><i class="legend-dot" style="background:${esc(v.color)}"></i>${esc(v.key)} ${fmt(cnt)}</span>`
                  : "";
              })
              .join("")}
          </div>
          <div class="cluster-card-foot">
            <strong>${fmt(c.paper_count)} papers</strong>
            <button type="button" class="cluster-fly-btn" data-open-cluster="${c.id}">
              Inspect on map ↗
            </button>
          </div>
        </article>
      `;
    })
    .join("");

  $$("[data-open-cluster]").forEach((btn) => {
    btn.addEventListener("click", () => onSelectCluster(Number(btn.dataset.openCluster)));
  });
}

export function renderConferenceTabs(state, onFilterConference) {
  if (!state.meta) return;
  const tabs = [{ conference: "", count: state.meta.total }, ...state.meta.counts];
  $("#conferenceTabs").innerHTML = tabs
    .map(
      (row) => `
        <button
          data-conference="${esc(row.conference)}"
          class="${state.paper.conference === row.conference ? "active" : ""}"
          aria-pressed="${state.paper.conference === row.conference}"
        >
          ${row.conference ? esc(row.conference) : "All venues"} <span>${fmt(row.count)}</span>
        </button>
      `
    )
    .join("");

  $$("#conferenceTabs button").forEach((el) => {
    el.addEventListener("click", () => onFilterConference(el.dataset.conference));
  });
}

export function populateCategories(state) {
  if (!state.meta) return;
  const categories = [...new Set(state.meta.matrix.map((row) => row.category))].sort();
  const optionsHtml =
    '<option value="">All research areas</option>' +
    categories.map((c) => `<option value="${esc(c)}">${esc(c)}</option>`).join("");
  $("#paperCategory").innerHTML = optionsHtml;
  $("#paperCategory").value = state.paper.category;

  const clusterCat = $("#clusterCategory");
  if (clusterCat) {
    clusterCat.innerHTML = optionsHtml;
    clusterCat.value = state.clusterView.category;
  }

  $("#questionCategory").innerHTML =
    '<option value="">All question areas</option>' +
    state.meta.question_categories
      .map((c) => `<option value="${esc(c)}">${esc(c)}</option>`)
      .join("");
}

export function renderPapersList(state, handlers) {
  $("#papersTotal").textContent = fmt(state.paper.total);
  const first = state.paper.total ? (state.paper.page - 1) * 24 + 1 : 0;
  const last = Math.min(state.paper.total, state.paper.page * 24);
  $("#resultsLabel").textContent = state.paper.total
    ? `Showing ${fmt(first)}–${fmt(last)} of ${fmt(state.paper.total)}`
    : "No matching papers";
  $("#paperPage").textContent = `Page ${state.paper.page} of ${Math.max(1, Math.ceil(state.paper.total / 24))}`;
  $("#paperPrev").disabled = state.paper.page <= 1;
  $("#paperNext").disabled = state.paper.page * 24 >= state.paper.total;
  $("#paperCategory").value = state.paper.category;
  $("#paperSort").value = state.paper.sort;
  $("#savedFilter").setAttribute("aria-pressed", state.paper.savedOnly ? "true" : "false");
  $("#savedCount").textContent = state.saved.size;

  // Show active micro-cluster filter pill if selected
  const clusterPill = $("#activeClusterPill");
  if (clusterPill) {
    const activeCluster =
      state.paper.clusterId !== null ? state.clustersById[state.paper.clusterId] : null;
    if (activeCluster) {
      $("#activeClusterName").textContent = `Cluster: ${activeCluster.label} (${fmt(activeCluster.paper_count)})`;
      clusterPill.hidden = false;
    } else {
      clusterPill.hidden = true;
    }
  }

  renderConferenceTabs(state, handlers.onFilterConference);

  if (!state.paper.items.length) {
    $("#paperResults").innerHTML = `
      <div class="empty-state">
        <strong>No papers found</strong>
        <p>Try a broader term or clear a filter.</p>
      </div>
    `;
    return;
  }

  const query = state.paper.q;
  $("#paperResults").innerHTML = state.paper.items
    .map((paper, index) => {
      const snippet = paper.summary || paper.abstract_preview || paper.source_topic || "";
      const isSaved = state.saved.has(paper.id);
      const hint = matchHint(paper, query);
      const cluster = state.clustersById[paper.cluster_id];
      return `
        <article
          class="paper-card ${paper.id === state.paper.selected ? "selected" : ""}"
          data-paper="${esc(paper.id)}"
          tabindex="0"
          role="button"
          aria-label="Open ${esc(paper.title)}"
        >
          <span class="paper-index">${String((state.paper.page - 1) * 24 + index + 1).padStart(2, "0")}</span>
          <div>
            <div class="paper-meta">
              <span class="pill ${confClass(paper.conference)}">${esc(paper.conference)}</span>
              <span class="topic-chip">${esc(cluster ? cluster.label : paper.category)}</span>
              ${hint ? `<span class="match-hint-badge">${esc(hint)}</span>` : ""}
            </div>
            <h3>${highlightText(paper.title, query)}</h3>
            <p>${highlightText(snippet, query)}</p>
            <div class="authors-line">${highlightText(paper.authors, query)}</div>
          </div>
          <button
            class="save-btn ${isSaved ? "saved" : ""}"
            data-save="${esc(paper.id)}"
            title="${isSaved ? "Remove saved paper" : "Save paper"}"
            aria-label="${isSaved ? "Remove saved paper" : "Save paper"}"
          >${isSaved ? "★" : "☆"}</button>
        </article>
      `;
    })
    .join("");

  $$("#paperResults [data-paper]").forEach((el) => {
    el.addEventListener("click", (event) => {
      if (!event.target.closest("[data-save]")) {
        handlers.onOpenPaper(el.dataset.paper);
      }
    });
    el.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        handlers.onOpenPaper(el.dataset.paper);
      }
    });
  });

  $$("#paperResults [data-save]").forEach((el) => {
    el.addEventListener("click", (event) => {
      event.stopPropagation();
      handlers.onToggleSave(el.dataset.save);
    });
  });
}

function drawerSection(title, content) {
  return content
    ? `<section class="drawer-section"><h3>${esc(title)}</h3><p>${esc(content)}</p></section>`
    : "";
}

export function renderPaperDrawer(paper, state, handlers) {
  const extra = paper.extra || {};
  const links = [
    ["Conference page", paper.url],
    ["PDF", extra.pdf_url],
    ["Supplemental", extra.supp_url],
    ["arXiv", extra.arxiv_url],
    ["OpenReview", paper.openreview_url],
    ["alphaXiv", extra.alphaxiv_url],
  ].filter(([, url]) => safeUrl(url));

  const clusterBtn = paper.cluster
    ? `<button class="cluster-tag-btn" data-drawer-cluster="${paper.cluster.id}">◈ ${esc(paper.cluster.label)} (${fmt(paper.cluster.paper_count)})</button>`
    : "";

  const bibtexBlock = extra.bibtex
    ? `
      <section class="drawer-section">
        <div class="bibtex-header">
          <h3>BibTeX citation</h3>
          <button class="copy-bib-btn" id="copyBibtexBtn">Copy BibTeX</button>
        </div>
        <pre class="bibtex-code">${esc(extra.bibtex)}</pre>
      </section>
    `
    : "";

  $("#drawerContent").innerHTML = `
    <div class="drawer-inner">
      <div class="drawer-top">
        <span>RESEARCH PAPER / ${esc(paper.conference)} ${esc(paper.year)}</span>
        <button class="drawer-close" id="drawerClose" aria-label="Close paper details">×</button>
      </div>
      <h2>${esc(paper.title)}</h2>
      <p class="drawer-authors">${esc(paper.authors)}</p>
      <div class="drawer-tags">
        <span class="pill ${confClass(paper.conference)}">${esc(paper.conference)}</span>
        <span>${esc(paper.category)}</span>
        ${clusterBtn}
        ${extra.track && extra.track !== "Main Conference" ? `<span>${esc(extra.track)}</span>` : ""}
        ${extra.decision ? `<span>${esc(extra.decision)}</span>` : ""}
        ${extra.pages ? `<span>pp. ${esc(extra.pages)}</span>` : ""}
      </div>
      <div class="drawer-actions">
        ${links
          .map(
            ([label, url]) =>
              `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(label)} ↗</a>`
          )
          .join("")}
        <button id="drawerSave"></button>
      </div>
      ${drawerSection("Summary", paper.summary)}
      ${drawerSection("Abstract", paper.abstract)}
      ${drawerSection("The problem", extra.problem)}
      ${drawerSection("Method", extra.method)}
      ${drawerSection("Reported results", extra.results)}
      ${drawerSection("Explain simply", extra.explain_simple)}
      ${drawerSection("Limitations", extra.limitations)}
      ${bibtexBlock}
      ${
        paper.questions.length
          ? `
            <section class="drawer-section">
              <h3>Questions this paper asks</h3>
              ${paper.questions
                .map(
                  (q) =>
                    `<button class="drawer-item" data-open-question="${esc(q.id)}">${esc(q.question)} →</button>`
                )
                .join("")}
            </section>
          `
          : ""
      }
      ${
        paper.same_area.length
          ? `
            <section class="drawer-section">
              <h3>${paper.neighbor_mode === "semantic" ? "Semantically closest across conferences" : "In the same broad area, across conferences"}</h3>
              ${paper.same_area
                .map(
                  (p) =>
                    `<button class="drawer-item" data-related-paper="${esc(p.id)}"><span class="pill ${confClass(p.conference)}">${esc(p.conference)}</span> ${esc(p.title)}${typeof p.similarity === "number" ? `<span class="sim-badge">${Math.round(p.similarity * 100)}%</span>` : ""}</button>`
                )
                .join("")}
            </section>
          `
          : ""
      }
    </div>
  `;

  $("#drawerClose").onclick = handlers.onClose;
  $("#drawerSave").onclick = () => handlers.onToggleSave(paper.id);
  updateDrawerSaveButton(state);

  const drawerCluster = $("[data-drawer-cluster]");
  if (drawerCluster) {
    drawerCluster.onclick = () => {
      handlers.onClose();
      handlers.onSelectCluster(Number(drawerCluster.dataset.drawerCluster));
    };
  }

  const copyBtn = $("#copyBibtexBtn");
  if (copyBtn && extra.bibtex) {
    copyBtn.onclick = async () => {
      try {
        await navigator.clipboard.writeText(extra.bibtex);
        toast("BibTeX copied to clipboard");
      } catch {
        toast("Could not access clipboard");
      }
    };
  }

  $$("[data-related-paper]").forEach((el) => {
    el.onclick = () => handlers.onOpenPaper(el.dataset.relatedPaper);
  });
  $$("[data-open-question]").forEach((el) => {
    el.onclick = () => handlers.onOpenQuestion(el.dataset.openQuestion);
  });
}

export function updateDrawerSaveButton(state) {
  const button = $("#drawerSave");
  if (button && state.currentPaper) {
    button.textContent = state.saved.has(state.currentPaper.id) ? "★ Saved" : "☆ Save paper";
  }
}

function statusLabel(status) {
  return (
    {
      verified: "Verified",
      partially_verified: "Partly verified",
      no_consensus: "No consensus",
    }[status] || "No checked answer"
  );
}

export function renderQuestionsList(state, onOpenQuestion) {
  $("#questionsTotal").textContent = fmt(state.question.total);
  $("#questionPage").textContent = `Page ${state.question.page} of ${Math.max(1, Math.ceil(state.question.total / 20))}`;
  $("#questionPrev").disabled = state.question.page <= 1;
  $("#questionNext").disabled = state.question.page * 20 >= state.question.total;
  $("#questionCategory").value = state.question.category;
  $("#questionStatus").value = state.question.status;

  $("#questionResults").innerHTML = state.question.items.length
    ? state.question.items
        .map(
          (q) => `
            <button class="question-card ${q.id === state.question.selected ? "selected" : ""}" data-question="${esc(q.id)}">
              <div class="question-card-top">
                <span class="category-name">${esc(q.category)}</span>
                <span class="paper-count">${fmt(q.paper_count)} papers</span>
              </div>
              <h3>${esc(q.question)}</h3>
              <p><i class="status-dot ${esc(q.status)}"></i>${esc(statusLabel(q.status))} · ${esc(q.group_name)}</p>
            </button>
          `
        )
        .join("")
    : '<div class="empty-state"><strong>No questions found</strong><p>Try a broader search or clear a filter.</p></div>';

  $$("[data-question]").forEach((el) => {
    el.onclick = () => onOpenQuestion(el.dataset.question);
  });
}

export function renderQuestionDetail(q, onOpenPaper) {
  const answer = q.answer || {};
  $("#questionDetail").innerHTML = `
    <div class="question-detail">
      <div class="detail-kicker">NEURIPS 2026 / RESEARCH QUESTION</div>
      <h2>${esc(q.question)}</h2>
      <div class="detail-meta">
        <span>${esc(q.category)}</span>
        <span>${esc(q.group_name)}</span>
        <span>${fmt(q.paper_count)} papers</span>
        <span>${esc(statusLabel(q.status))}</span>
      </div>
      ${
        q.bottom_line
          ? `<div class="answer-box"><small>What the papers report</small><p>${esc(q.bottom_line)}</p></div>`
          : `<div class="answer-box"><small>Question summary</small><p>No consolidated answer has been checked for this question yet. Explore the papers below.</p></div>`
      }
      ${
        q.approaches.length
          ? `<section class="detail-section"><h3>Approaches in the papers</h3><ul>${q.approaches.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></section>`
          : ""
      }
      ${
        answer.convergence?.length
          ? `<section class="detail-section"><h3>Where papers agree</h3>${answer.convergence.slice(0, 8).map((x) => `<div class="answer-claim">${esc(x.claim)}<small>${fmt(x.papers)} supporting papers</small></div>`).join("")}</section>`
          : ""
      }
      ${
        answer.contested?.length
          ? `<section class="detail-section"><h3>Where they disagree</h3>${answer.contested.slice(0, 5).map((x) => `<div class="answer-claim"><strong>${esc(x.topic)}</strong><p class="subtle">A: ${esc(x.side_a)}<br>B: ${esc(x.side_b)}</p></div>`).join("")}</section>`
          : ""
      }
      ${
        answer.gaps?.length
          ? `<section class="detail-section"><h3>What is missing</h3><ul>${answer.gaps.slice(0, 7).map((x) => `<li>${esc(x)}</li>`).join("")}</ul></section>`
          : ""
      }
      <section class="detail-section">
        <h3>Papers asking this question (${fmt(q.papers.length)})</h3>
        ${q.papers.map((p) => `<button class="detail-paper" data-q-paper="${esc(p.id)}">${esc(p.title)} →</button>`).join("")}
      </section>
      <p class="chart-caption">Checked answers summarize paper abstracts and can be wrong. Read the underlying paper before relying on a claim.</p>
    </div>
  `;

  $$("[data-q-paper]").forEach((el) => {
    el.onclick = () => onOpenPaper(el.dataset.qPaper);
  });
}
