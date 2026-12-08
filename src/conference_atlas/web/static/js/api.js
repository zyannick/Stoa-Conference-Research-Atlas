/**
 * Shared DOM helpers, formatting, search highlighting, and JSON API client.
 */

export const $ = (selector) => document.querySelector(selector);
export const $$ = (selector) => [...document.querySelectorAll(selector)];

export const fmt = (value) => Number(value || 0).toLocaleString("en-US");

const ESCAPE_MAP = {
  "&": "&amp;",
  "<": "&lt;",
  ">": "&gt;",
  '"': "&quot;",
  "'": "&#39;",
};

export const esc = (value) =>
  String(value ?? "").replace(/[&<>"']/g, (ch) => ESCAPE_MAP[ch]);

export const safeUrl = (value) => (/^https?:\/\//i.test(value || "") ? value : "");

export const confClass = (value) =>
  String(value || "").toLowerCase().replace(/[^a-z0-9_-]/g, "");

export function queryTerms(query) {
  return String(query || "")
    .trim()
    .split(/\s+/)
    .map((t) => t.replace(/[^\w-]/g, ""))
    .filter((t) => t.length >= 2)
    .slice(0, 8);
}

export function highlightText(text, query) {
  const safe = esc(text);
  const terms = queryTerms(query);
  if (!terms.length || !safe) return safe;
  const escapedPattern = terms
    .map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"))
    .join("|");
  return safe.replace(new RegExp(`(${escapedPattern})`, "gi"), "<mark>$1</mark>");
}

export function matchHint(paper, query) {
  const terms = queryTerms(query);
  if (!terms.length) return "";
  const titleLower = (paper.title || "").toLowerCase();
  const missingFromTitle = terms.filter((t) => !titleLower.includes(t.toLowerCase()));
  if (!missingFromTitle.length) return "";

  const hits = [];
  const authorsLower = (paper.authors || "").toLowerCase();
  const bodyLower = `${paper.summary || ""} ${paper.abstract_preview || ""}`.toLowerCase();
  const topicLower = `${paper.source_topic || ""} ${paper.category || ""}`.toLowerCase();

  if (missingFromTitle.some((t) => authorsLower.includes(t.toLowerCase()))) hits.push("authors");
  if (missingFromTitle.some((t) => bodyLower.includes(t.toLowerCase()))) hits.push("abstract");
  if (missingFromTitle.some((t) => topicLower.includes(t.toLowerCase()))) hits.push("topic");
  return hits.length ? `Matched in ${hits.join(" & ")}` : "";
}

export function debounce(fn, delay = 240) {
  let timer = null;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), delay);
  };
}

let toastTimer = null;
export function toast(message) {
  const el = $("#toast");
  if (!el) return;
  el.textContent = message;
  el.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 3000);
}

export async function api(path, options) {
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok || data.error) {
    throw new Error(data.error || `Request failed (${response.status})`);
  }
  return data;
}

export function currentParams() {
  return new URL(location.href).searchParams;
}

export function setRoute(view, key = "", value = "") {
  const url = new URL(location.href);
  url.searchParams.set("view", view);
  url.searchParams.delete("paper");
  url.searchParams.delete("question");
  if (key) {
    url.searchParams.set(key, value);
  }
  history.replaceState(null, "", url);
}
