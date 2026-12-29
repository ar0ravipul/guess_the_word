const app = document.querySelector("#app");
const apiBase =
  window.WORD_DUEL_API_URL ||
  (["localhost", "127.0.0.1"].includes(location.hostname)
    ? "http://127.0.0.1:5000"
    : "");
const tokenKey = "word-duel-session";
let token = sessionStorage.getItem(tokenKey);
let state;
let screen = "menu";
let busy = false;
let busyMessage = "Working...";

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
  const contentType = response.headers.get("content-type") || "";
  if (response.status !== 204 && !contentType.includes("application/json")) {
    throw new Error(
      `The API returned a non-JSON response (HTTP ${response.status}). Check the Render API URL.`,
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

async function ensureSession() {
  if (!apiBase) {
    throw new Error(
      "Set window.WORD_DUEL_API_URL in frontend/config.js to your Render service URL, then redeploy Vercel.",
    );
  }
  if (token) {
    try {
      state = await request("/api/state");
      return;
    } catch (error) {
      if (error.status !== 401) {
        throw error;
      }
      sessionStorage.removeItem(tokenKey);
      token = null;
    }
  }
  if (!token) {
    const created = await request("/api/session", {
      method: "POST",
      includeToken: false,
    });
    token = created.token;
    sessionStorage.setItem(tokenKey, token);
    state = created.state;
  }
}

function button(label, action, className = "", level = "") {
  return `<button type="button" data-action="${action}" data-level="${level}" class="${className}"${busy ? " disabled" : ""}>${label}</button>`;
}

function loadingStatus() {
  return `<p class="loading" role="status"><span class="spinner" aria-hidden="true"></span>${escapeHtml(busyMessage)}</p>`;
}

function renderMenu(message = "") {
  screen = "menu";
  app.innerHTML = `
    <div class="setup-card">
      <p class="eyebrow">Guess the Word</p>
      <h1>Choose your mode</h1>
      <p>Play against an AI-chosen word, or challenge a friend.</p>
      ${message ? `<p class="error" role="alert">${escapeHtml(message)}</p>` : ""}
      <div class="mode-menu">
        ${button("<strong>Solo Player</strong><span>Guess an AI-chosen hidden word</span>", "solo-menu")}
        ${button("<strong>Two Players</strong><span>One player chooses the word</span>", "setup-menu", "secondary-button")}
      </div>
    </div>`;
}

function renderSoloMenu(message = "") {
  screen = "solo";
  app.innerHTML = `
    <div class="setup-card">
      <p class="eyebrow">Solo Player</p>
      <h1>Choose a difficulty</h1>
      <p>The harder the level, the longer the AI's word.</p>
      ${message ? `<p class="error" role="alert">${escapeHtml(message)}</p>` : ""}
      <div class="mode-menu">
        ${button("<strong>Easy</strong><span>3-5 letters</span>", "start-solo", "", "easy")}
        ${button("<strong>Medium</strong><span>6-7 letters</span>", "start-solo", "", "medium")}
        ${button("<strong>Hard</strong><span>8-9 letters</span>", "start-solo", "", "hard")}
        ${button("Back to menu", "menu", "secondary-button")}
      </div>
      ${busy ? loadingStatus() : ""}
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
    ? `<div class="result ${state.won ? "win" : "loss"}" role="status">
        <h2>${state.won ? "You found it!" : "So close!"}</h2>
        <p>The word was <strong>${escapeHtml(state.secret_word)}</strong>.</p>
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
      ${button("New word", "reset", "secondary-button")}
    </header>
    ${result}
    <div class="board" aria-label="Guess history">${board}</div>
    ${!ended ? `<p class="attempt-count">${state.attempts} / ${state.max_guesses} guesses</p>` : ""}
    ${busy ? loadingStatus() : ""}`;
}

function render(message = "") {
  if (state.mode) {
    renderGame(message);
  } else if (screen === "solo") {
    renderSoloMenu(message);
  } else if (screen === "setup") {
    renderSetup(message);
  } else {
    renderMenu(message);
  }
}

async function run(action, loadingMessage = "Working...") {
  if (busy) {
    return;
  }
  busyMessage = loadingMessage;
  busy = true;
  render();
  try {
    state = await action();
    busy = false;
    render();
  } catch (error) {
    busy = false;
    render(error.message);
  }
}

app.addEventListener("click", (event) => {
  const target = event.target.closest("[data-action]");
  if (!target || busy) {
    return;
  }
  const { action, level } = target.dataset;
  if (action === "menu") {
    renderMenu();
  } else if (action === "solo-menu") {
    renderSoloMenu();
  } else if (action === "setup-menu") {
    renderSetup();
  } else if (action === "start-solo") {
    run(
      () => request("/api/solo", { method: "POST", body: { level } }),
      "The AI is choosing a word...",
    );
  } else if (action === "hint") {
    run(
      () => request("/api/hint", { method: "POST", body: {} }),
      "Getting your hint...",
    );
  } else if (action === "reset") {
    run(() => request("/api/reset", { method: "POST", body: {} }));
  }
});

app.addEventListener("submit", (event) => {
  event.preventDefault();
  if (busy) {
    return;
  }
  const form = event.target;
  const word = new FormData(form).get("word");
  if (form.id === "setup-form") {
    run(() => request("/api/setup", { method: "POST", body: { word } }));
  } else if (form.id === "guess-form") {
    run(() => request("/api/guess", { method: "POST", body: { word } }));
  }
});

ensureSession()
  .then(() => render())
  .catch((error) => {
    app.innerHTML = `<p class="error" role="alert">${escapeHtml(error.message)}</p>`;
  });
