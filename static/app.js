/**
 * app.js
 * ------
 * Plain DOM + fetch, no framework. The whole frontend is ~150 lines
 * because the tutoring logic itself lives server-side in socratic_engine;
 * this file's only job is rendering the conversation and talking to the
 * three JSON endpoints (/api/session, /api/message, /api/hint).
 */

const state = {
  sessionId: null,
  subject: "math",
  hintLevel: 0,
};

const el = {
  pills: document.querySelectorAll(".pill"),
  resetBtn: document.getElementById("resetBtn"),
  startScreen: document.getElementById("startScreen"),
  topicInput: document.getElementById("topicInput"),
  startBtn: document.getElementById("startBtn"),
  chatThread: document.getElementById("chatThread"),
  composer: document.getElementById("composer"),
  messageInput: document.getElementById("messageInput"),
  sendBtn: document.getElementById("sendBtn"),
  stuckBtn: document.getElementById("stuckBtn"),
  staircase: document.getElementById("staircase"),
};

// --------------------------------------------------------------------- //
// Subject selection (only meaningful before a session has started)
// --------------------------------------------------------------------- //
el.pills.forEach((pill) => {
  pill.addEventListener("click", () => {
    if (state.sessionId) return; // locked once a conversation has begun
    el.pills.forEach((p) => p.classList.remove("is-active"));
    pill.classList.add("is-active");
    state.subject = pill.dataset.subject;
  });
});

// --------------------------------------------------------------------- //
// Starting a session
// --------------------------------------------------------------------- //
el.startBtn.addEventListener("click", async () => {
  const topic = el.topicInput.value.trim();
  setBusy(el.startBtn, true);
  try {
    const data = await postJSON("/api/session", { subject: state.subject, topic });
    state.sessionId = data.session.id;
    state.hintLevel = data.session.hint_level || 0;

    el.startScreen.hidden = true;
    el.chatThread.hidden = false;
    el.composer.hidden = false;
    el.resetBtn.hidden = false;
    el.pills.forEach((p) => (p.style.opacity = "0.5"));

    if (topic) appendMessage("student", topic);
    appendMessage("tutor", data.reply);
    updateStaircase(state.hintLevel);
    focusComposer();
  } catch (err) {
    appendMessage("error", friendlyError(err));
  } finally {
    setBusy(el.startBtn, false);
  }
});

// --------------------------------------------------------------------- //
// Sending a regular message
// --------------------------------------------------------------------- //
async function sendMessage() {
  const message = el.messageInput.value.trim();
  if (!message || !state.sessionId) return;

  appendMessage("student", message);
  el.messageInput.value = "";
  resizeTextarea(el.messageInput);

  const thinkingNode = appendMessage("thinking", "thinking…");
  setBusy(el.sendBtn, true);
  try {
    const data = await postJSON("/api/message", {
      session_id: state.sessionId,
      message,
    });
    thinkingNode.remove();
    appendMessage("tutor", data.reply);
    updateStaircase(data.hint_level);
  } catch (err) {
    thinkingNode.remove();
    appendMessage("error", friendlyError(err));
  } finally {
    setBusy(el.sendBtn, false);
  }
}

el.sendBtn.addEventListener("click", sendMessage);
el.messageInput.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    sendMessage();
  }
});
el.messageInput.addEventListener("input", () => resizeTextarea(el.messageInput));

// --------------------------------------------------------------------- //
// "I'm stuck" hint button
// --------------------------------------------------------------------- //
el.stuckBtn.addEventListener("click", async () => {
  if (!state.sessionId) return;
  const thinkingNode = appendMessage("thinking", "thinking of a nudge…");
  setBusy(el.stuckBtn, true);
  try {
    const data = await postJSON("/api/hint", { session_id: state.sessionId });
    thinkingNode.remove();
    appendMessage("tutor", data.reply);
    updateStaircase(data.hint_level);
  } catch (err) {
    thinkingNode.remove();
    appendMessage("error", friendlyError(err));
  } finally {
    setBusy(el.stuckBtn, false);
  }
});

// --------------------------------------------------------------------- //
// New session
// --------------------------------------------------------------------- //
el.resetBtn.addEventListener("click", async () => {
  if (state.sessionId) {
    try {
      await postJSON("/api/reset", { session_id: state.sessionId });
    } catch (_err) {
      // Resetting is best-effort; the UI moves on regardless.
    }
  }
  state.sessionId = null;
  state.hintLevel = 0;
  el.chatThread.innerHTML = "";
  el.chatThread.hidden = true;
  el.composer.hidden = true;
  el.resetBtn.hidden = true;
  el.topicInput.value = "";
  el.startScreen.hidden = false;
  el.pills.forEach((p) => (p.style.opacity = "1"));
  updateStaircase(0);
});

// --------------------------------------------------------------------- //
// Rendering helpers
// --------------------------------------------------------------------- //
function appendMessage(role, text) {
  const wrapper = document.createElement("div");
  wrapper.className = `msg msg--${role}`;

  const glyph = document.createElement("div");
  glyph.className = "msg__glyph";
  glyph.textContent = role === "student" ? "" : "?";

  const bubble = document.createElement("div");
  bubble.className = "msg__bubble";
  bubble.textContent = text;

  wrapper.appendChild(glyph);
  wrapper.appendChild(bubble);
  el.chatThread.appendChild(wrapper);
  el.chatThread.scrollTop = el.chatThread.scrollHeight;
  return wrapper;
}

function updateStaircase(level) {
  state.hintLevel = level;
  el.staircase.querySelectorAll(".step").forEach((step) => {
    const stepLevel = Number(step.dataset.level);
    step.classList.toggle("is-filled", stepLevel <= level);
  });
}

function resizeTextarea(textarea) {
  textarea.style.height = "auto";
  textarea.style.height = `${Math.min(textarea.scrollHeight, 140)}px`;
}

function focusComposer() {
  el.messageInput.focus();
}

function setBusy(button, busy) {
  button.disabled = busy;
}

function friendlyError(err) {
  return `Something went wrong talking to the tutor: ${err.message}`;
}

// --------------------------------------------------------------------- //
// Networking
// --------------------------------------------------------------------- //
async function postJSON(url, body) {
  const response = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.error || `Request failed with status ${response.status}`);
  }
  return data;
}
