const notice = document.querySelector("#notice");
const accountForm = document.querySelector("#account-form");
const paperResults = document.querySelector("#paper-results");
const searchButton = document.querySelector("#search-button");
const workspace = document.querySelector("#workspace");
const followedTopicList = document.querySelector("#followed-topic-list");
const sourceNames = { arxiv: "arXiv", openalex: "OpenAlex", crossref: "Crossref", semantic_scholar: "Semantic Scholar" };
const queryFields = { q: "paper-query", field: "search-field", category: "search-category", date_from: "date-from", date_to: "date-to", open_access: "open-access", min_citations: "min-citations", sort: "search-sort" };
let noticeTimer, pollTimer, activeSession = null, currentPage = 1, currentQuery = null;
let searchController, searchVersion = 0;
const expandedPapers = new Set();
const byId = id => document.getElementById(id);
const setText = (id, text) => { if (byId(id)) byId(id).textContent = text; };
function element(tag, className, text) {
  const item = document.createElement(tag);
  if (className) item.className = className;
  if (text != null) item.textContent = text;
  return item;
}
function link(text, url, className = "") {
  const item = element("a", className, text);
  try { const parsed = new URL(url); item.href = ["https:", "http:"].includes(parsed.protocol) ? parsed.href : "#"; }
  catch { item.href = "#"; }
  item.target = "_blank";
  item.rel = "noreferrer";
  return item;
}
function showNotice(message, isError = false) {
  window.clearTimeout(noticeTimer);
  notice.textContent = message;
  notice.classList.toggle("error", isError);
  notice.hidden = false;
  noticeTimer = window.setTimeout(() => { notice.hidden = true; }, 6500);
}
async function requestJson(url, options = {}) {
  const response = await fetch(url, { ...options, headers: { ...(options.body ? { "Content-Type": "application/json" } : {}), ...options.headers } });
  const body = response.status === 204 ? null : await response.json();
  if (!response.ok) {
    const detail = Array.isArray(body?.detail) ? body.detail.map(item => item.msg).join("; ") : body?.detail;
    throw new Error(body?.message || detail || `Request failed (${response.status})`);
  }
  return body;
}
if (accountForm) accountForm.addEventListener("submit", async event => {
  event.preventDefault();
  const action = event.submitter?.dataset.action;
  if (!action) return;
  const username = accountForm.elements.username.value.trim(), password = accountForm.elements.password.value;
  try {
    await requestJson(action === "register" ? "/api/users" : "/api/login", { method: "POST", body: JSON.stringify(action === "register" ? { username, password, email: accountForm.elements.email.value.trim() } : { username, password }) });
    window.location.reload();
  } catch (error) { showNotice(error.message, true); }
});

function readQuery(fallbackTopic = "") {
  const query = {};
  for (const [key, id] of Object.entries(queryFields)) {
    const value = byId(id)?.value.trim() || "";
    if (value !== "") query[key] = key === "open_access" ? value === "true" : key === "min_citations" ? Number(value) : value;
  }
  if (!query.q && !query.category && fallbackTopic) query.q = fallbackTopic;
  if (!query.q && !query.category) throw new Error("Enter a research topic or choose an arXiv category first.");
  return query;
}
function updateQuerySummary() {
  const active = ["search-field", "search-category", "date-from", "date-to", "open-access", "min-citations"].filter(id => {
    const value = byId(id)?.value;
    return value && value !== "all";
  }).length;
  setText("filter-count", active);
  if (byId("filter-count")) byId("filter-count").hidden = !active;
  const topic = byId("paper-query")?.value.trim() || byId("search-category")?.value || "Your next research topic";
  setText("subscription-topic", topic + (active ? ` · ${active} ${active === 1 ? "filter" : "filters"}` : ""));
}
function fillQuery(query) {
  for (const [key, id] of Object.entries(queryFields)) {
    if (byId(id)) byId(id).value = query[key] == null ? (["field", "sort"].includes(key) ? (key === "field" ? "all" : "relevance") : "") : String(query[key]);
  }
  updateQuerySummary();
}
function emptyState(title, description) {
  const box = element("div", "empty-state research-empty");
  box.append(element("span", "empty-search-symbol", "⌕"), element("h3", "", title), element("p", "", description));
  paperResults.replaceChildren(box);
}
function createPaperCard(paper, index) {
  const card = element("article", "paper-card");
  const body = element("div", "paper-card-body");
  const rank = (currentPage - 1) * Number(byId("paper-limit").value) + index + 1;
  card.append(element("span", "paper-number", String(rank).padStart(2, "0")), body);
  const meta = element("div", "paper-meta");
  const parsed = new Date(paper.published || "invalid");
  meta.append(element("span", "", Number.isNaN(parsed.getTime()) ? String(paper.year || "Date unavailable") : parsed.toLocaleDateString("en", { year: "numeric", month: "short", day: "numeric" })));
  if (paper.publication_type) meta.append(element("span", "", paper.publication_type.replaceAll("-", " ")));
  const title = element("h3", "paper-title"); title.append(link(paper.title, paper.url));
  const authors = paper.authors || [];
  const authorText = authors.length ? authors.slice(0, 5).join(", ") + (authors.length > 5 ? ` +${authors.length - 5} more` : "") : "Authors unavailable";
  const authorLine = element("p", "paper-authors", authorText); authorLine.title = authors.join(", ");
  const stats = element("div", "paper-reading-meta");
  const citations = element("span", "paper-stat", paper.citation_count == null ? "Citations unavailable" : `${paper.citation_count.toLocaleString()} citations · ${sourceNames[paper.citation_source] || "source unavailable"}`);
  citations.title = Object.entries(paper.citation_counts || {}).map(([name, count]) => `${sourceNames[name] || name}: ${count}`).join(" · ");
  stats.append(citations, element("span", `paper-stat${paper.open_access === true ? " oa" : ""}`, paper.open_access === true ? "Open access" : paper.open_access === false ? "Closed access" : "Access unknown"));
  body.append(meta, title, authorLine, stats);
  if (paper.abstract) {
    const key = paper.doi || paper.arxiv_id || `${paper.source}:${paper.source_id}`;
    const excerpt = element("p", "paper-excerpt", paper.abstract);
    const full = element("p", "paper-abstract", paper.abstract);
    full.id = `paper-abstract-${index}`;
    const toggle = element("button", "abstract-toggle"); toggle.type = "button";
    toggle.setAttribute("aria-controls", full.id);
    function syncAbstract() {
      const open = expandedPapers.has(key);
      excerpt.hidden = open; full.hidden = !open;
      toggle.textContent = open ? "Show less −" : "Read full abstract ＋";
      toggle.setAttribute("aria-expanded", String(open));
    }
    toggle.addEventListener("click", () => { expandedPapers.has(key) ? expandedPapers.delete(key) : expandedPapers.add(key); syncAbstract(); });
    syncAbstract(); body.append(excerpt, full, toggle);
  } else body.append(element("p", "paper-excerpt", "Abstract unavailable from the current sources."));
  const footer = element("div", "paper-card-footer"), sources = element("div", "paper-source-links");
  for (const [name, url] of Object.entries(paper.source_urls || {})) sources.append(link(sourceNames[name] || name, url));
  if (!sources.children.length) sources.append(element("span", "", Object.keys(paper.sources || {}).map(name => sourceNames[name] || name).join(" · ")));
  footer.append(sources, link(paper.open_access_url ? "Read open-access version ↗" : "Read paper ↗", paper.open_access_url || paper.url, "paper-read-link"));
  body.append(footer);
  return card;
}
function renderSearch(result) {
  activeSession = result.session_id;
  paperResults.removeAttribute("aria-busy");
  paperResults.replaceChildren(...result.papers.map(createPaperCard));
  if (!result.papers.length) {
    const states = Object.values(result.provider_status || {}).filter(status => status !== "unsupported");
    const unavailable = states.length && states.every(status => ["error", "cooldown"].includes(status));
    emptyState(result.loading ? "Connecting the dots…" : unavailable ? "The sources need a moment." : "A little room to explore.", result.loading ? "Your first papers will appear here shortly." : unavailable ? "Research sources are temporarily unavailable. Please try again shortly." : "Try a broader topic, fewer filters, or discover more candidates below.");
  }
  setText("results-label", result.provisional ? "PREVIEW · SOURCES STILL SEARCHING" : result.loading ? "DISCOVERING MORE PAPERS" : "YOUR RESEARCH, GATHERED");
  setText("active-query-title", currentQuery?.q || currentQuery?.category || "Research results");
  setText("results-count", `${result.total.toLocaleString()} papers · ${result.candidates.toLocaleString()} candidates explored`);
  setText("page-indicator", `Page ${currentPage}`);
  byId("paging").hidden = !result.total && !result.can_expand;
  byId("previous-page").disabled = result.provisional || currentPage <= 1;
  byId("next-page").disabled = result.provisional || !result.has_more;
  byId("expand-search").disabled = result.loading || !result.can_expand;
  const statusBox = byId("provider-status"); statusBox.replaceChildren();
  for (const [name, status] of Object.entries(result.provider_status || {})) {
    const text = { ok: "ready", empty: "no matches", loading: "searching", error: "unavailable", cooldown: "retry later", unsupported: "not used for this filter" }[status] || status;
    const chip = element("span", "provider-chip", `${sourceNames[name] || name} · ${text}`);
    chip.dataset.status = status;
    chip.title = result.provider_skipped?.[name] || `${result.provider_counts?.[name] || 0} candidates retrieved`;
    statusBox.append(chip);
  }
  if (result.stale) statusBox.prepend(element("p", "stale-warning", `Sources are unavailable. Showing saved papers from ${Math.max(1, Math.round(result.data_age_seconds / 60))} minutes ago.`));
  window.clearTimeout(pollTimer);
  if (result.loading) pollTimer = window.setTimeout(() => loadPage().catch(error => showNotice(error.message, true)), 1500);
}
async function loadPage() {
  const sid = activeSession, page = currentPage;
  const result = await requestJson(`/api/search/${sid}?page=${page}&page_size=${byId("paper-limit").value}`);
  if (sid === activeSession && page === currentPage) renderSearch(result);
}
async function startSearch() {
  let query;
  try { query = readQuery(); } catch (error) { showNotice(error.message, true); return; }
  searchController?.abort(); searchController = new AbortController();
  const version = ++searchVersion;
  window.clearTimeout(pollTimer); expandedPapers.clear();
  currentQuery = query; currentPage = 1; activeSession = null;
  searchButton.disabled = true; searchButton.textContent = "Searching…";
  paperResults.setAttribute("aria-busy", "true");
  setText("results-label", "SEARCHING YOUR TOPIC");
  byId("advanced-filters")?.removeAttribute("open");
  try {
    const result = await requestJson(`/api/search?${new URLSearchParams(query)}`, { signal: searchController.signal });
    if (version !== searchVersion) return;
    activeSession = result.session_id;
    if (byId("paper-limit").value === "20") renderSearch(result); else await loadPage();
  } catch (error) { if (error.name !== "AbortError") showNotice(error.message, true); }
  finally {
    if (version === searchVersion) { searchButton.disabled = false; searchButton.textContent = "Search papers ↗"; paperResults.removeAttribute("aria-busy"); }
  }
}
byId("search-form")?.addEventListener("submit", event => { event.preventDefault(); startSearch(); });
byId("previous-page")?.addEventListener("click", () => { currentPage -= 1; loadPage().catch(error => showNotice(error.message, true)); });
byId("next-page")?.addEventListener("click", () => { currentPage += 1; loadPage().catch(error => showNotice(error.message, true)); });
byId("expand-search")?.addEventListener("click", async () => {
  try { byId("expand-search").disabled = true; await requestJson(`/api/search/${activeSession}/expand`, { method: "POST" }); await loadPage(); }
  catch (error) { showNotice(error.message, true); }
});
byId("paper-limit")?.addEventListener("change", () => { currentPage = 1; if (activeSession) loadPage().catch(error => showNotice(error.message, true)); });
byId("search-sort")?.addEventListener("change", () => { if (currentQuery) startSearch(); });
byId("reset-filters")?.addEventListener("click", () => {
  for (const id of ["date-from", "date-to", "search-category", "open-access", "min-citations"]) byId(id).value = "";
  byId("search-field").value = "all"; updateQuerySummary();
});
for (const id of Object.values(queryFields)) byId(id)?.addEventListener("input", updateQuerySummary);
document.querySelectorAll("[data-query]").forEach(button => button.addEventListener("click", () => { byId("paper-query").value = button.dataset.query; updateQuerySummary(); startSearch(); }));

async function loadFollowedTags() {
  const [followed, categories] = await Promise.all([requestJson(`/api/users/${workspace.dataset.userId}/tags`), requestJson("/api/tags")]);
  followedTopicList.replaceChildren();
  for (const tag of categories) { const option = element("option", "", tag.name); option.value = tag.name; byId("search-category").append(option); }
  for (const tag of followed) {
    const chip = element("button", "followed-topic-chip", tag.name); chip.type = "button";
    chip.addEventListener("click", () => { byId("search-category").value = tag.name; updateQuerySummary(); startSearch(); });
    followedTopicList.append(chip);
  }
  if (!followed.length) followedTopicList.append(element("span", "topic-loading", "Add a topic in your profile, or search anything above."));
}
function queryName(query) { return (byId("saved-name")?.value.trim() || query.q || query.category || "My research").slice(0, 100); }
async function loadSavedSearches() {
  const records = await requestJson("/api/saved-searches"), container = byId("saved-searches");
  container.replaceChildren();
  if (!records.length) container.append(element("p", "shelf-empty", "Save a search above or follow a topic below. Your research will be right here."));
  for (const record of records) {
    const row = element("article", "saved-search-card"), info = element("div", "saved-search-info"), actions = element("div", "saved-search-actions");
    const title = element("strong", "", record.name), state = element("span", `saved-state${record.consent_at && !record.enabled ? " pending" : ""}`, record.enabled ? "Email on" : record.consent_at ? "Email paused" : "Saved search");
    const query = JSON.parse(record.query);
    info.append(title, state, element("p", "", (query.q || query.category || "Saved filters") + (record.consent_at && record.email ? ` · ${record.email}` : "")));
    function action(label, work) {
      const button = element("button", "", label); button.type = "button";
      button.onclick = async () => { button.disabled = true; try { await work(); } catch (error) { showNotice(error.message, true); } finally { button.disabled = false; } };
      actions.append(button);
    }
    action("Run search ↗", async () => { fillQuery(query); byId("saved-name").value = record.name; await startSearch(); byId("search-form").scrollIntoView({ behavior: "auto", block: "center" }); });
    if (record.consent_at) {
      if (record.enabled) action("Pause email", async () => { await requestJson(`/api/saved-searches/${record.id}/pause`, { method: "POST" }); await loadSavedSearches(); });
      else action("Resume email", async () => { await requestJson(`/api/saved-searches/${record.id}/resume`, { method: "POST" }); await loadSavedSearches(); showNotice("Email updates resumed."); });
    }
    action("Remove", async () => { await requestJson(`/api/saved-searches/${record.id}`, { method: "DELETE" }); await loadSavedSearches(); });
    row.append(info, actions); container.append(row);
  }
}
byId("save-search")?.addEventListener("click", async () => {
  const button = byId("save-search"); button.disabled = true;
  try { const query = readQuery(); await requestJson("/api/saved-searches", { method: "POST", body: JSON.stringify({ name: queryName(query), query }) }); await loadSavedSearches(); showNotice("Search saved to your research shelf."); }
  catch (error) { showNotice(error.message, true); } finally { button.disabled = false; }
});
byId("subscription-form")?.addEventListener("submit", async event => {
  event.preventDefault();
  const status = byId("subscription-status"), button = byId("subscribe-button");
  button.disabled = true; button.textContent = "Finding papers & sending…"; status.textContent = ""; status.classList.remove("error");
  try {
    const query = readQuery(byId("saved-name").value.trim());
    const result = await requestJson("/api/saved-searches", { method: "POST", body: JSON.stringify({ name: queryName(query), query, email: byId("subscription-email").value.trim(), email_consent: true }) });
    const messages = {
      sent: `You're following this topic. Your first brief with ${result.delivery.papers} papers has been sent.`,
      recently_sent: "You're following this topic. Your research brief was already sent — check your inbox.",
      already_received: "You're following this topic. You've already received the current papers; new ones will follow.",
      no_results: "You're following this topic. No papers match these filters yet. Try broadening your search.",
      not_configured: "Topic followed. Email delivery is not configured yet.",
      daily_limit: "Topic followed. Today's email limit has been reached; delivery will resume later.",
    };
    status.textContent = messages[result.delivery.reason] || "Topic followed, but sending failed. Please try again shortly.";
    status.classList.toggle("error", ["delivery_failed", "sources_unavailable", "retry_later"].includes(result.delivery.reason));
    await loadSavedSearches();
  } catch (error) { status.textContent = error.message; status.classList.add("error"); }
  finally { button.disabled = false; button.textContent = "Follow this topic →"; }
});
async function initialize() {
  if (!workspace) return;
  const jobs = await Promise.allSettled([loadFollowedTags(), loadSavedSearches()]);
  if (jobs.some(job => job.status === "rejected")) showNotice("Some saved topics couldn't load. You can still search papers.", true);
  const params = new URLSearchParams(window.location.search), query = {};
  for (const key of Object.keys(queryFields)) if (params.has(key)) query[key] = params.get(key);
  if (Object.keys(query).length) fillQuery(query);
  updateQuerySummary();
  if (query.q || query.category) startSearch();
  window.addEventListener("focus", () => loadSavedSearches().catch(() => {}));
}
initialize();
