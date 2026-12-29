const app = document.querySelector("#app");
const tabs = document.querySelector("#app-tabs");
const playerBar = document.querySelector("#player-bar");

const main = document.querySelector("main");
const apiBase =
  window.WORD_DUEL_API_URL ||
  (["localhost", "127.0.0.1"].includes(location.hostname)
    ? "http://127.0.0.1:5001"
    : "");
const tokenKey = "word-duel-session";
const favoritesKey = "guess-the-word-favorites";
const recentSoloWordsKey = "guess-the-word-recent-solo-words";
let token = sessionStorage.getItem(tokenKey);
const favoritesKey = "guess-the-word-favorites";
const recentSoloWordsKey = "guess-the-word-recent-solo-words";
const playerProfileKey = "guess-the-word-player-profile";
let state;
let profile = loadPlayerProfile();
let profileDraft = profile || { name: "", age: "" };
let screen = "menu";
let activeTab = "play";
let busy = false;
let busyMessage = "Working...";
let activeLevel = "";
let favorites = loadFavorites();
let recentSoloWords = loadRecentSoloWords();
let searchOpen = false;
let favoritesQuery = "";
let holdTimer = 0;
let holdButton = null;
let hasRendered = false;
let lastPointer = null;

function loadPlayerProfile() {
  try {
    const saved = JSON.parse(localStorage.getItem(playerProfileKey) || "null");
    if (
      typeof saved?.name === "string" &&
      saved.name.trim() &&
      Number.isInteger(saved.age) &&
      saved.age >= 5 &&
      saved.age <= 120
    ) {
      return { name: saved.name.trim(), age: saved.age };
    }
    return null;
  } catch (error) {
    console.warn("Player profile could not be loaded.", error);
    return null;
  }
}


function loadFavorites() {
  try {
    const saved = JSON.parse(localStorage.getItem(favoritesKey) || "[]");
    return Array.isArray(saved)
      ? saved.filter((favorite) => typeof favorite?.word === "string")
      : [];
  } catch (error) {
    console.warn("Saved words could not be loaded.", error);
    return [];
  }
}

function saveFavorites() {
  try {
    localStorage.setItem(favoritesKey, JSON.stringify(favorites));
  } catch (error) {
    console.error("Saved words could not be stored.", error);
  }
}

function loadRecentSoloWords() {
  try {
    const saved = JSON.parse(localStorage.getItem(recentSoloWordsKey) || "[]");
    return Array.isArray(saved)
      ? [
          ...new Set(
            saved
              .filter((word) => typeof word === "string")
              .map((word) => word.toUpperCase())
              .filter((word) => /^[A-Z]{3,9}$/.test(word)),
          ),
        ].slice(-100)
      : [];
  } catch (error) {
    console.warn("Recent solo words could not be loaded.", error);
    return [];
  }
}

function rememberCompletedSoloWord() {
  if (
    state.mode !== "solo" ||
    !state.game_over ||
    !state.secret_word ||
    recentSoloWords.includes(state.secret_word)
  ) {
    return;
  }
  recentSoloWords = [...recentSoloWords, state.secret_word].slice(-100);
  try {
    localStorage.setItem(recentSoloWordsKey, JSON.stringify(recentSoloWords));
  } catch (error) {
    console.error("Recent solo words could not be stored.", error);
  }
}

function heartIcon() {
  return `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1.1-1.1a5.5 5.5 0 0 0-7.8 7.8l1.1 1.1L12 21l7.8-7.5 1.1-1.1a5.5 5.5 0 0 0-.1-7.8Z"/></svg>`;
}

function favoriteButton(word) {
  const saved = favorites.some((favorite) => favorite.word === word);
  const action = saved ? "remove-favorite" : "save-favorite";
  const label = saved ? `Remove ${word} from favorites` : `Save ${word} to favorites`;
  return `<button type="button" class="favorite-button${saved ? " is-saved" : ""}" data-action="${action}" data-word="${escapeHtml(word)}" aria-label="${label}" aria-pressed="${saved}" title="${label}">${heartIcon()}</button>`;
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (character) => {
    const entities = {
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    };
    return entities[character];
  });
}

async function request(path, { method = "GET", body, includeToken = true } = {}) {
  const headers = {};
  if (includeToken && token) {
    headers.Authorization = `Bearer ${token}`;
  }
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
  }

  const response = await fetch(`${apiBase}${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (response.status === 429) {
    const retryAfter = response.headers.get("Retry-After");
    const retryMinutes =
      retryAfter && Number.isFinite(Number(retryAfter))
        ? Math.max(1, Math.ceil(Number(retryAfter) / 60))
        : null;
    throw new Error(
      retryMinutes
        ? `Too many requests. Try again in about ${retryMinutes} minute${retryMinutes === 1 ? "" : "s"}.`
        : "Too many requests. Please try again later.",
    );
  }
  const contentType = response.headers.get("content-type") || "";
  if (response.status !== 204 && !contentType.includes("application/json")) {
    throw new Error(
      `The API returned a non-JSON response (HTTP ${response.status}). Check the API URL.`,
    );
  }
  const data = response.status === 204 ? {} : await response.json();
  if (!response.ok) {
    const error = new Error(data.error || "The backend request failed.");
    error.status = response.status;
    throw error;
  }
  return data;
}

function clearGameSession() {
  sessionStorage.removeItem(tokenKey);
  token = null;
  state = undefined;
}

async function ensureGameState() {
  if (token) {
    try {
      return await request("/api/state");
    } catch (error) {
      if (error.status !== 401) {
        throw error;
      }
      clearGameSession();
    }
  }
  const created = await request("/api/session", {
    method: "POST",
    includeToken: false,
  });
  token = created.token;
  sessionStorage.setItem(tokenKey, token);
  return created.state;
}

async function ensureSession() {
  if (!apiBase) {
    throw new Error(
      "Set window.WORD_DUEL_API_URL in frontend/config.js to your Render service URL, then redeploy Vercel.",
    );
  }
  if (profile) {
    state = await ensureGameState();
  }
}

function button(label, action, className = "", level = "") {
  const isProgress = action === "start-solo" && busy && activeLevel === level;
  const content = isProgress
    ? `<span class="progress-label">Choosing a word...</span><span class="button-progress" role="progressbar" aria-label="AI is choosing a word"></span>`
    : label;
  return `<button type="button" data-action="${action}" data-level="${level}" class="${className}${isProgress ? " progress-button" : ""}"${busy ? " disabled" : ""}${isProgress ? ' aria-busy="true"' : ""}>${content}</button>`;
}

function loadingStatus() {
  return `<p class="loading" role="status"><span class="spinner" aria-hidden="true"></span>${escapeHtml(busyMessage)}</p>`;
}

function renderTabs() {
  const ready = Boolean(profile);
  tabs.hidden = !ready;
  playerBar.hidden = !ready;
  tabs.classList.toggle("favorites-active", activeTab === "favorites");
  tabs.innerHTML = ready
    ? `
      <span class="tab-glider" aria-hidden="true"></span>
      <button type="button" role="tab" data-tab="play" aria-selected="${activeTab === "play"}">Play</button>
      <button type="button" role="tab" data-tab="favorites" aria-selected="${activeTab === "favorites"}">Favorites <span class="favorite-count">${favorites.length}</span></button>`
    : "";
  playerBar.innerHTML = ready
    ? `<span>Hi, <strong>${escapeHtml(profile.name)}</strong></span><button type="button" class="secondary-button" data-action="edit-player"${busy ? " disabled" : ""}>Change player</button>`
    : "";
}

function renderPlayerForm(message = "") {
  screen = "profile";
  app.innerHTML = `
    <div class="setup-card">
      <p class="eyebrow">Guess the Word</p>
      <h1>Tell us about you</h1>
      <p>Your age helps us choose a suitable word level. Your name stays in this browser.</p>
      ${message ? `<p class="error" role="alert">${escapeHtml(message)}</p>` : ""}
      <form id="player-form" class="guess-form">
        <label for="player-name">Your name</label>
        <input id="player-name" name="name" type="text" maxlength="50" autocomplete="name" value="${escapeHtml(profileDraft.name)}" required>
        <label for="player-age">Your age</label>
        <input id="player-age" name="age" type="number" min="5" max="120" step="1" inputmode="numeric" value="${escapeHtml(profileDraft.age)}" required>
        <button type="submit"${busy ? " disabled" : ""}>Continue</button>
      </form>
    </div>
    ${busy ? loadingStatus() : ""}`;

}

function renderFavorites(message = "") {
  screen = "favorites";
  const query = favoritesQuery.trim().toLowerCase();
  const visibleFavorites = favorites.filter((favorite) =>
    favorite.word.toLowerCase().includes(query),
  );
  const rows = visibleFavorites
    .map(
      (favorite) => `
        <li class="favorite-row" data-favorite-word="${escapeHtml(favorite.word)}">
          <div>
            <strong>${escapeHtml(favorite.word)}</strong>
            <span>${escapeHtml(favorite.level || "Saved word")}</span>
          </div>
          ${favoriteButton(favorite.word)}
        </li>`,
    )
    .join("");

  app.innerHTML = `
    <div class="setup-card favorites-card">
      <p class="eyebrow">Your collection</p>
      <div class="favorites-heading">
        <h1>Favorite words</h1>
        <button type="button" class="secondary-button search-trigger" data-action="search-toggle" aria-expanded="${searchOpen}">Search</button>
      </div>
      <div class="search-expand${searchOpen ? " is-open" : ""}">
        <label class="visually-hidden" for="favorite-search">Search saved words</label>
        <input id="favorite-search" type="search" placeholder="Search saved words" value="${escapeHtml(favoritesQuery)}" tabindex="${searchOpen ? "0" : "-1"}" aria-hidden="${!searchOpen}">
      </div>
      ${message ? `<p class="error" role="alert">${escapeHtml(message)}</p>` : ""}
      ${
        favorites.length
          ? `<ul class="favorites-list">${rows}</ul>
            <p class="empty-search"${visibleFavorites.length ? " hidden" : ""}>No saved words match that search.</p>`
          : `<p class="empty-favorites">Finish a round and tap the heart to save a word here.</p>`
      }
    </div>`;
}

function renderMenu(message = "") {
  screen = "menu";
  app.innerHTML = `
    <div class="setup-card">
      <p class="eyebrow">Welcome, ${escapeHtml(profile.name)}</p>
      <h1>Choose your mode</h1>
      <p>Play against an AI-chosen word, or challenge a friend.</p>
      ${message ? `<p class="error" role="alert">${escapeHtml(message)}</p>` : ""}
      <div class="mode-menu">
        ${button("<strong>Solo Player</strong><span>Guess an AI-chosen hidden word</span>", "solo-menu")}
        ${button("<strong>Two Players</strong><span>One player chooses the word</span>", "setup-menu", "secondary-button")}
      </div>
    </div>`;
}

function playerAgeSettings(age) {
  if (age <= 8) {
    return { level: "easy", ageBand: "5-8", label: "Easy" };
  }
  if (age <= 12) {
    return { level: "medium", ageBand: "9-12", label: "Medium" };
  }
  return { level: "hard", ageBand: "13+", label: "Hard" };
}

function renderSoloMenu(message = "") {
  screen = "solo";
  const settings = playerAgeSettings(profile.age);
  app.innerHTML = `
    <div class="setup-card">
      <p class="eyebrow">Solo Player</p>
      <h1>Your age-based word</h1>
      <p>Age group ${settings.ageBand} uses ${settings.label} difficulty and age-appropriate vocabulary.</p>
      ${message ? `<p class="error" role="alert">${escapeHtml(message)}</p>` : ""}
      <div class="mode-menu">
        ${button("<strong>Start a word</strong><span>Difficulty is set from your age</span>", "start-solo", "", settings.level)}
        ${button("Back to menu", "menu", "secondary-button")}
      </div>
      ${busy && !activeLevel ? loadingStatus() : ""}
    </div>`;
}

function renderSetup(message = "") {
  screen = "setup";
  app.innerHTML = `
    <div class="setup-card">
      <p class="eyebrow">Pass &amp; Play</p>
      <h1>Choose a hidden word</h1>
      <p>Player 1, choose a word from 3 to 12 letters, then pass the device to Player 2.</p>
      ${message ? `<p class="error" role="alert">${escapeHtml(message)}</p>` : ""}
      <form id="setup-form" class="guess-form">
        <label for="secret-word">Secret word</label>
        <div class="guess-row">
          <input id="secret-word" name="word" type="password" minlength="3" maxlength="12" autocomplete="off" required autofocus>
          <button type="submit">Hide word</button>
        </div>
      </form>
      ${button("Back to menu", "menu", "secondary-button")}
    </div>`;
}

function renderGame(message = "") {
  screen = "game";
  const ended = state.game_over;
  if (ended) {
    rememberCompletedSoloWord();
  }
  const title = state.mode === "solo" ? `Solo - ${state.level_label}` : "Pass & Play";
  const board = state.guesses
    .map(
      ({ word, marks }) => `
        <div class="guess" style="--tile-count:${word.length}">
          ${[...word]
            .map((letter, index) => `<span class="tile ${marks[index]}">${letter}</span>`)
            .join("")}
        </div>`,
    )
    .join("");
  const hint = state.hint
    ? `<p class="hint" role="status"><strong>${state.hint_source === "nvidia" ? "AI hint:" : "Fallback hint:"}</strong> ${escapeHtml(state.hint)}</p>`
    : "";
  const result = ended
    ? `<div class="result ${state.won ? "win" : "loss"}">
        <div role="status">
          <h2>${state.won ? "You found it!" : "So close!"}</h2>
          <p>The word was <strong>${escapeHtml(state.secret_word)}</strong>.</p>
        </div>
        ${favoriteButton(state.secret_word)}
      </div>`
    : `<div class="hint-area">
        ${!state.hint_used ? button("Ask AI for a hint", "hint", "hint-button") : ""}
        ${hint}
      </div>
      ${message ? `<p class="error" role="alert">${escapeHtml(message)}</p>` : ""}
      <form id="guess-form" class="guess-form">
        <label for="guess">${state.mode === "solo" ? "Enter your guess" : "Player 2, enter a guess"}</label>
        <div class="guess-row">
          <input id="guess" name="word" type="text" maxlength="${state.word_length}" autocomplete="off" required autofocus>
          <button type="submit">Guess</button>
        </div>
      </form>`;

  app.innerHTML = `
    <header class="game-header">
      <div>
        <p class="eyebrow">${escapeHtml(title)}</p>
        <h1>Guess the Word</h1>
        ${state.mode === "solo" ? '<p class="word-source ai-source">AI provided</p>' : ""}
      </div>
      <button type="button" class="secondary-button hold-confirm" data-action="reset" title="Hold to start a new word" aria-label="Hold to start a new word. Keyboard activation resets immediately."><span class="hold-label">New word</span><span class="hold-hint">Hold to confirm</span></button>
    </header>
    ${result}
    <div class="board" aria-label="Guess history">${board}</div>
    ${!ended ? `<p class="attempt-count">${state.attempts} / ${state.max_guesses} guesses</p>` : ""}
    ${busy ? loadingStatus() : ""}`;
}

function render(message = "") {
  renderTabs();
  if (!profile) {
    renderPlayerForm(message);
  } else if (activeTab === "favorites") {

    renderFavorites(message);
  } else if (state.mode) {
    renderGame(message);
  } else if (screen === "solo") {
    renderSoloMenu(message);
  } else if (screen === "setup") {
    renderSetup(message);
  } else {
    renderMenu(message);
  }
  if (!hasRendered) {
    app.classList.add("content-handoff");
    hasRendered = true;
  }
}

async function run(action, loadingMessage = "Working...", progressLevel = "") {
  if (busy) {
    return;
  }
  busyMessage = loadingMessage;
  activeLevel = progressLevel;
  busy = true;
  render();
  let message = "";
  try {
    state = await action();
  } catch (error) {
    message = error.message;
    if (error.status === 401 && profile) {
      clearGameSession();
    }

  } finally {
    busy = false;
    activeLevel = "";
  }
  render(message);
}

function toggleFavorite(word) {
  const isSaved = favorites.some((favorite) => favorite.word === word);
  favorites = isSaved
    ? favorites.filter((favorite) => favorite.word !== word)
    : [...favorites, { word, level: state.level_label || "Two Players" }];
  saveFavorites();
  render();
}

function cancelHold() {
  if (holdTimer) {
    window.clearTimeout(holdTimer);
    holdTimer = 0;
  }
  if (holdButton) {
    holdButton.classList.remove("is-holding");
    const hint = holdButton.querySelector(".hold-hint");
    if (hint) {
      hint.textContent = "Hold to confirm";
    }
    holdButton.setAttribute(
      "aria-label",
      "Hold to start a new word. Keyboard activation resets immediately.",
    );
    holdButton = null;
  }
}

function startHold(buttonTarget) {
  if (busy) {
    return;
  }
  cancelHold();
  holdButton = buttonTarget;
  holdButton.classList.add("is-holding");
  const hint = holdButton.querySelector(".hold-hint");
  if (hint) {
    hint.textContent = "Keep holding...";
  }
  holdButton.setAttribute("aria-label", "Keep holding to start a new word");
  holdTimer = window.setTimeout(() => {
    holdTimer = 0;
    holdButton = null;
    run(() => request("/api/reset", { method: "POST", body: {} }));
  }, 850);
}

function applyMotion(event) {
  const supportsMotion =
    window.matchMedia("(hover: hover) and (pointer: fine)").matches &&
    !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (!supportsMotion) {
    return;
  }

  const targetButton = event.target.closest("button");
  if (
    targetButton &&
    main.contains(targetButton) &&
    !targetButton.classList.contains("hold-confirm")
  ) {
    const bounds = targetButton.getBoundingClientRect();
    const x = event.clientX - bounds.left;
    const y = event.clientY - bounds.top;
    const magneticX = ((x / bounds.width) * 2 - 1) * 3;
    const magneticY = ((y / bounds.height) * 2 - 1) * 3;
    targetButton.style.setProperty("--mag-x", `${magneticX.toFixed(1)}px`);
    targetButton.style.setProperty("--mag-y", `${magneticY.toFixed(1)}px`);
  }

  if (!app.contains(event.target)) {
    return;
  }

  const bounds = app.getBoundingClientRect();
  const x = event.clientX - bounds.left;
  const y = event.clientY - bounds.top;
  const now = performance.now();
  const elapsed = lastPointer ? Math.max(now - lastPointer.time, 1) : 1;
  const velocityX = lastPointer ? (x - lastPointer.x) / elapsed : 0;
  const velocityY = lastPointer ? (y - lastPointer.y) / elapsed : 0;
  const clamp = (value) => Math.max(-5, Math.min(5, value));
  const tiltX = clamp(-((y / bounds.height - 0.5) * 5) - velocityY * 0.35);
  const tiltY = clamp((x / bounds.width - 0.5) * 5 + velocityX * 0.35);
  app.style.setProperty("--tilt-x", `${tiltX.toFixed(2)}deg`);
  app.style.setProperty("--tilt-y", `${tiltY.toFixed(2)}deg`);
  app.classList.add("is-tilting");
  lastPointer = { x, y, time: now };
}

function resetMotion(event) {
  const targetButton = event.target.closest("button");
  if (
    targetButton &&
    main.contains(targetButton) &&
    !targetButton.contains(event.relatedTarget)
  ) {
    targetButton.style.setProperty("--mag-x", "0px");
    targetButton.style.setProperty("--mag-y", "0px");
  }
}

tabs.addEventListener("click", (event) => {
  const tab = event.target.closest("[data-tab]");
  if (!tab) {
    return;
  }
  activeTab = tab.dataset.tab;
  render();
});

app.addEventListener("click", (event) => {
  const target = event.target.closest("[data-action]");
  if (!target) {
    return;
  }
  const { action, level } = target.dataset;
  if (action === "save-favorite" || action === "remove-favorite") {
    toggleFavorite(target.dataset.word);
  } else if (action === "search-toggle") {
    searchOpen = !searchOpen;
    if (!searchOpen) {
      favoritesQuery = "";
    }
    render();
    if (searchOpen) {
      app.querySelector("#favorite-search").focus();
    }
  } else if (busy) {
    return;

  } else if (action === "menu") {
    renderMenu();
  } else if (action === "solo-menu") {
    renderSoloMenu();
  } else if (action === "setup-menu") {
    renderSetup();
  } else if (action === "start-solo") {
    run(
      () =>
        request("/api/solo", {
          method: "POST",
          body: {
            level,
            age: profile.age,
            excluded_words: recentSoloWords,
          },

        }),
      "The AI is choosing a word...",
      level,
    );
  } else if (action === "hint") {
    run(
      () => request("/api/hint", { method: "POST", body: {} }),
      "Getting your hint...",
    );
  } else if (action === "reset") {
    if (event.detail === 0) {
      run(() => request("/api/reset", { method: "POST", body: {} }));
    }
  }
});

app.addEventListener("input", (event) => {
  if (event.target.id !== "favorite-search") {
    return;
  }
  favoritesQuery = event.target.value;
  const query = favoritesQuery.trim().toLowerCase();
  let matches = 0;
  app.querySelectorAll(".favorite-row").forEach((row) => {
    row.hidden = !row.dataset.favoriteWord.toLowerCase().includes(query);
    if (!row.hidden) {
      matches += 1;
    }
  });
  const emptySearch = app.querySelector(".empty-search");
  if (emptySearch) {
    emptySearch.hidden = matches > 0;
  }
});

app.addEventListener("input", (event) => {
  if (event.target.id !== "favorite-search") {
    return;
  }
  favoritesQuery = event.target.value;
  const query = favoritesQuery.trim().toLowerCase();
  let matches = 0;
  app.querySelectorAll(".favorite-row").forEach((row) => {
    row.hidden = !row.dataset.favoriteWord.toLowerCase().includes(query);
    if (!row.hidden) {
      matches += 1;
    }
  });
  const emptySearch = app.querySelector(".empty-search");
  if (emptySearch) {
    emptySearch.hidden = matches > 0;
  }
});

app.addEventListener("submit", (event) => {
  event.preventDefault();
  if (busy) {
    return;
  }
  const form = event.target;
  if (form.id === "player-form") {
    const formData = new FormData(form);
    const newProfile = {
      name: String(formData.get("name")).trim(),
      age: Number(formData.get("age")),
    };
    profileDraft = newProfile;
    if (
      !newProfile.name ||
      !Number.isInteger(newProfile.age) ||
      newProfile.age < 5 ||
      newProfile.age > 120
    ) {
      render("Enter your name and an age between 5 and 120.");
      return;
    }
    run(async () => {
      localStorage.setItem(playerProfileKey, JSON.stringify(newProfile));
      profile = newProfile;
      profileDraft = newProfile;
      return ensureGameState();
    });
    return;
  }
  const word = new FormData(form).get("word");
  if (form.id === "setup-form") {
    run(() => request("/api/setup", { method: "POST", body: { word } }));
  } else if (form.id === "guess-form") {
    run(() => request("/api/guess", { method: "POST", body: { word } }));
  }
});

playerBar.addEventListener("click", (event) => {
  if (!event.target.closest('[data-action="edit-player"]') || busy) {
    return;
  }
  profileDraft = { ...profile };
  profile = null;
  activeTab = "play";
  render();
});

main.addEventListener("pointerdown", (event) => {
  const targetButton = event.target.closest("button");
  if (!targetButton) {
    return;
  }

  const bounds = targetButton.getBoundingClientRect();
  targetButton.style.setProperty("--origin-x", `${event.clientX - bounds.left}px`);
  targetButton.style.setProperty("--origin-y", `${event.clientY - bounds.top}px`);
  targetButton.classList.remove("origin-active");
  void targetButton.offsetWidth;
  targetButton.classList.add("origin-active");
  window.setTimeout(() => targetButton.classList.remove("origin-active"), 600);
  if (targetButton.dataset.action === "reset" && event.isPrimary) {
    targetButton.setPointerCapture(event.pointerId);
    startHold(targetButton);
  }
});

main.addEventListener("pointermove", applyMotion);
main.addEventListener("pointerout", (event) => {
  resetMotion(event);
  if (
    holdButton &&
    event.target.closest("button") === holdButton &&
    !holdButton.contains(event.relatedTarget)
  ) {
    cancelHold();
  }
});

app.addEventListener("pointerleave", () => {
  app.style.setProperty("--tilt-x", "0deg");
  app.style.setProperty("--tilt-y", "0deg");
  app.classList.remove("is-tilting");
  lastPointer = null;
});
window.addEventListener("pointerup", cancelHold);
window.addEventListener("pointercancel", cancelHold);


ensureSession()
  .then(() => render())
  .catch((error) => {
    app.innerHTML = `<p class="error" role="alert">${escapeHtml(error.message)}</p>`;
    renderTabs();
    app.classList.add("content-handoff");
    hasRendered = true;
  });
