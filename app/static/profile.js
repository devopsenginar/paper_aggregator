const notice = document.querySelector("#notice");
const profileLayout = document.querySelector(".profile-layout");
const userId = profileLayout.dataset.userId;
const topicSelect = document.querySelector("#topic-select");
const topicList = document.querySelector("#topic-list");
const topicCount = document.querySelector("#topic-count");

let noticeTimer;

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

async function loadTopics() {
  const [available, selected] = await Promise.all([
    requestJson("/api/tags"),
    requestJson(`/api/users/${userId}/tags`),
  ]);
  const selectedNames = new Set(selected.map((tag) => tag.name));
  topicSelect.replaceChildren(new Option("Choose a topic", ""));
  for (const tag of available) {
    if (selectedNames.has(tag.name)) continue;
    const option = new Option(
      tag.description ? `${tag.name} — ${tag.description}` : tag.name,
      tag.name,
    );
    topicSelect.append(option);
  }
  topicSelect.disabled = topicSelect.options.length === 1;
  topicList.replaceChildren();
  topicCount.textContent = String(selected.length);

  if (selected.length === 0) {
    const empty = document.createElement("p");
    empty.className = "empty-inline";
    empty.textContent = "No topics selected yet. Add one above to personalize your reading list.";
    topicList.append(empty);
    return;
  }

  for (const tag of selected) {
    const row = document.createElement("div");
    row.className = "managed-topic";
    const info = document.createElement("div");
    info.className = "managed-topic-info";
    const name = document.createElement("strong");
    name.textContent = tag.name;
    const description = document.createElement("span");
    description.textContent = tag.description || "Research category";
    info.append(name, description);
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "remove-topic";
    remove.textContent = "Remove";
    remove.setAttribute("aria-label", `Remove ${tag.name} from followed topics`);
    remove.addEventListener("click", async () => {
      remove.disabled = true;
      try {
        await requestJson(
          `/api/users/${userId}/tags/${encodeURIComponent(tag.name)}`,
          { method: "DELETE" },
        );
        await loadTopics();
        showNotice(`${tag.name} removed from your topics.`);
      } catch (error) {
        remove.disabled = false;
        showNotice(error.message, true);
      }
    });
    row.append(info, remove);
    topicList.append(row);
  }
}

document.querySelector("#topic-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const tag = topicSelect.value;
  if (!tag) return;
  try {
    await requestJson(`/api/users/${userId}/tags`, {
      method: "POST",
      body: JSON.stringify({ tag }),
    });
    await loadTopics();
    showNotice(`${tag} added to your followed topics.`);
  } catch (error) {
    showNotice(error.message, true);
  }
});

document.querySelector("#password-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const currentPassword = form.elements.current_password.value;
  const newPassword = form.elements.new_password.value;
  if (newPassword !== form.elements.confirm_password.value) {
    showNotice("The new password and confirmation do not match.", true);
    return;
  }

  try {
    await requestJson(`/api/users/${userId}`, {
      method: "PUT",
      body: JSON.stringify({
        current_password: currentPassword,
        new_password: newPassword,
      }),
    });
    form.reset();
    showNotice("Your password has been updated.");
  } catch (error) {
    showNotice(error.message, true);
  }
});

document.querySelector("#email-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const email = form.elements.email.value.trim();
  try {
    await requestJson(`/api/users/${userId}`, {
      method: "PATCH",
      body: JSON.stringify({ email }),
    });
    form.elements.email.value = email.toLowerCase();
    showNotice("Your email address has been updated.");
  } catch (error) {
    showNotice(error.message, true);
  }
});

document.querySelector("#logout-button").addEventListener("click", async () => {
  try {
    await requestJson("/api/logout", { method: "POST" });
    window.location.assign("/");
  } catch (error) {
    showNotice(error.message, true);
  }
});

loadTopics().catch((error) => showNotice(`Could not load your topics: ${error.message}`, true));
