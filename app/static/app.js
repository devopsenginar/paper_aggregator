const notice = document.querySelector("#notice");
const accountForm = document.querySelector("#account-form");
const paperResults = document.querySelector("#paper-results");
const searchButton = document.querySelector("#search-button");
const workspace = document.querySelector("#workspace");
const followedTopicList = document.querySelector("#followed-topic-list");

let noticeTimer;
let followedTags = [];

function showNotice(message, isError = false) {
  window.clearTimeout(noticeTimer);
  notice.textContent = message;
  notice.classList.toggle("error", isError);
  notice.hidden = false;
  noticeTimer = window.setTimeout(() => {
    notice.hidden = true;
  }, 5500);
}

async function requestJson(url, options = {}) {
  const response = await fetch(url, {
    ...options,
    headers: {
      ...(options.body ? { "Content-Type": "application/json" } : {}),
      ...options.headers,
    },
  });
  const body = response.status === 204 ? null : await response.json();
  if (!response.ok) {
    const details = body?.errors ? ` ${JSON.stringify(body.errors)}` : "";
    throw new Error(`${body?.message || `Request failed (${response.status})`}${details}`);
  }
  return body;
}

async function loadFollowedTags() {
  const userId = workspace.dataset.userId;
  followedTags = await requestJson(`/api/users/${userId}/tags`);
  followedTopicList.replaceChildren();

  if (followedTags.length === 0) {
    const empty = document.createElement("span");
    empty.className = "topic-loading";
    empty.textContent = "No followed topics yet.";
    followedTopicList.append(empty);
    searchButton.disabled = true;
    paperResults.innerHTML = '<div class="empty-state"><div class="empty-icon" aria-hidden="true">✳</div><h3>Your reading list starts in your profile.</h3><p>Add one or more topics to your profile, then come back to search across them.</p><a class="empty-state-link" href="/profile">Manage followed topics →</a></div>';
    return;
  }

  for (const tag of followedTags) {
    const chip = document.createElement("span");
    chip.className = "followed-topic-chip";
    chip.textContent = tag.name;
    followedTopicList.append(chip);
  }
  searchButton.disabled = false;
}

if (accountForm) {
  accountForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const action = event.submitter?.dataset.action;
    const username = accountForm.elements.username.value.trim();
    const password = accountForm.elements.password.value;
    const email = accountForm.elements.email.value.trim();
    if (!action) return;

    try {
      const endpoint = action === "register" ? "/api/users" : "/api/login";
      const credentials = action === "register"
        ? { username, email, password }
        : { username, password };
      await requestJson(endpoint, {
        method: "POST",
        body: JSON.stringify(credentials),
      });
      window.location.reload();
    } catch (error) {
      showNotice(error.message, true);
    }
  });
}

function createPaperCard(paper, index) {
  const card = document.createElement("article");
  card.className = "paper-card";
  card.style.animationDelay = `${Math.min(index, 8) * 35}ms`;

  const meta = document.createElement("div");
  meta.className = "paper-meta";
  const source = document.createElement("span");
  source.className = "source-pill";
  source.textContent = paper.source;
  const published = document.createElement("span");
  const parsedDate = new Date(paper.published);
  published.textContent = Number.isNaN(parsedDate.getTime())
    ? paper.published
    : parsedDate.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
  meta.append(source, published);

  const heading = document.createElement("h3");
  heading.className = "paper-title";
  const titleLink = document.createElement("a");
  titleLink.href = paper.url;
  titleLink.target = "_blank";
  titleLink.rel = "noreferrer";
  titleLink.textContent = paper.title;
  heading.append(titleLink);

  const authors = document.createElement("p");
  authors.className = "paper-authors";
  authors.textContent = paper.authors.length ? paper.authors.join(", ") : "Author information unavailable";

  const abstract = document.createElement("p");
  abstract.className = "paper-abstract";
  abstract.textContent = paper.abstract;
  abstract.hidden = true;
  const toggle = document.createElement("button");
  toggle.className = "abstract-toggle";
  toggle.type = "button";
  toggle.textContent = "Read abstract +";
  toggle.setAttribute("aria-expanded", "false");
  toggle.addEventListener("click", () => {
    abstract.hidden = !abstract.hidden;
    toggle.textContent = abstract.hidden ? "Read abstract +" : "Hide abstract −";
    toggle.setAttribute("aria-expanded", String(!abstract.hidden));
  });

  card.append(meta, heading, authors, abstract, toggle);
  return card;
}

document.querySelector("#search-form")?.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (followedTags.length === 0) {
    showNotice("Add at least one followed topic from your profile to find papers.", true);
    return;
  }
  searchButton.disabled = true;
  searchButton.innerHTML = "Searching…";
  paperResults.innerHTML = '<div class="empty-state"><div class="empty-icon" aria-hidden="true">…</div><h3>Looking for something good.</h3><p>Fetching recent papers across your followed topics.</p></div>';

  try {
    const limit = document.querySelector("#paper-limit").value;
    const topicResults = await Promise.all(
      followedTags.map(async (tag) => {
        const papers = await requestJson(
          `/api/papers?tag=${encodeURIComponent(tag.name)}&limit=${encodeURIComponent(limit)}`,
        );
        return papers;
      }),
    );
    const uniquePapers = new Map();
    for (const papers of topicResults) {
      for (const paper of papers) uniquePapers.set(paper.source_id, paper);
    }
    const papers = [...uniquePapers.values()]
      .sort((left, right) => Date.parse(right.published) - Date.parse(left.published))
      .slice(0, Number(limit));
    paperResults.replaceChildren();
    document.querySelector("#results-label").textContent = "YOUR TOPICS · LATEST RESEARCH";
    document.querySelector("#results-count").textContent = `${papers.length} ${papers.length === 1 ? "PAPER" : "PAPERS"}`;

    if (papers.length === 0) {
      paperResults.innerHTML = '<div class="empty-state"><div class="empty-icon" aria-hidden="true">⌕</div><h3>No papers found yet.</h3><p>There are no recent papers in your followed topics. Check back later.</p></div>';
      return;
    }
    papers.forEach((paper, index) => paperResults.append(createPaperCard(paper, index)));
  } catch (error) {
    paperResults.innerHTML = '<div class="empty-state"><div class="empty-icon" aria-hidden="true">!</div><h3>We couldn’t load papers.</h3><p>Check that the API and arXiv service are available, then try again.</p></div>';
    showNotice(error.message, true);
  } finally {
    searchButton.disabled = false;
    searchButton.innerHTML = 'Find papers <span aria-hidden="true">↗</span>';
  }
});

async function initialize() {
  if (!workspace) return;
  try {
    await loadFollowedTags();
  } catch (error) {
    followedTopicList.textContent = "Could not load your followed topics.";
    searchButton.disabled = true;
    showNotice(`Could not load your followed topics: ${error.message}`, true);
  }
}

initialize();
