// tally front end. Plain JavaScript, no build step, no third-party code.
// Talks ONLY to same-origin /api/... (no CORS), so the web server must forward /api/ to the API.
// Every piece of user data is written with textContent, never innerHTML.
"use strict";

const $ = (sel) => document.querySelector(sel);

function h(tag, attrs, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value);
  }
  for (const child of children) {
    if (child == null) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

// ---- talking to the API ------------------------------------------------------------------
class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

async function api(path, { method = "GET", body, admin } = {}) {
  const headers = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (admin) headers.Authorization = `Bearer ${admin}`;

  let res;
  try {
    res = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  } catch {
    throw new ApiError("Cannot reach the server. Is it running?", 0);
  }
  if (res.status === 204) return null;

  const type = res.headers.get("Content-Type") || "";
  if (!type.includes("application/json")) {
    // Typical when the web server answers /api/... itself instead of forwarding it to the API.
    const hint =
      res.status === 429 ? "Too many requests, slow down a little."
      : res.status === 413 ? "That request is too large."
      : res.status === 502 || res.status === 504 ? `The API is not answering (${res.status}). Is the api service up?`
      : `Expected JSON from ${path} but got "${type || "nothing"}" (HTTP ${res.status}). Is /api/ forwarded to the API?`;
    throw new ApiError(hint, res.status);
  }
  const data = await res.json();
  if (!res.ok) {
    const detail = Array.isArray(data.detail) ? data.detail.map((d) => d.msg).join("; ") : data.detail;
    throw new ApiError(detail || `HTTP ${res.status}`, res.status);
  }
  return data;
}

// ---- small helpers -----------------------------------------------------------------------
function notice(message, kind = "error") {
  const box = $("#notice");
  if (!box) return;
  if (!message) {
    box.hidden = true;
    return;
  }
  box.textContent = message;
  box.className = `notice ${kind}`;
  box.hidden = false;
}

function voterId() {
  let id = localStorage.getItem("tally.voter");
  if (!id) {
    id = (crypto.randomUUID ? crypto.randomUUID() : String(Math.random()).slice(2) + Date.now()).replace(/[^A-Za-z0-9_-]/g, "");
    localStorage.setItem("tally.voter", id);
  }
  return id;
}

const adminToken = {
  get: () => sessionStorage.getItem("tally.admin") || "",
  set: (t) => sessionStorage.setItem("tally.admin", t),
};

function plural(n, word) {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}

function when(iso) {
  const d = new Date(iso);
  return d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

async function footer() {
  try {
    const v = await api("/api/version");
    $("#version").textContent = `${v.app} ${v.version} · commit ${String(v.commit).slice(0, 7)}`;
  } catch {
    $("#version").textContent = "tally · version unknown";
  }
  try {
    const hz = await api("/api/healthz");
    $("#health").className = "dot ok";
    $("#health").title = `API healthy · store: ${hz.store}`;
  } catch (e) {
    $("#health").className = "dot bad";
    $("#health").title = `API unhealthy: ${e.message}`;
  }
}

// ---- home page ---------------------------------------------------------------------------
function optionInput(value = "") {
  const input = h("input", { name: "option", maxlength: "80", placeholder: "Option", value });
  const remove = h("button", { type: "button", class: "ghost icon", "aria-label": "Remove option" }, "×");
  const row = h("div", { class: "option-row" }, input, remove);
  remove.addEventListener("click", () => {
    if (document.querySelectorAll("#options .option-row").length > 2) row.remove();
  });
  return row;
}

async function loadPolls() {
  const list = $("#polls");
  try {
    const polls = await api("/api/polls");
    list.replaceChildren();
    if (polls.length === 0) {
      list.append(h("li", { class: "muted" }, "No polls yet. Create the first one below."));
      return;
    }
    for (const p of polls) {
      list.append(
        h(
          "li",
          {},
          h(
            "a",
            { class: "poll-link", href: `/p/${p.id}` },
            h("span", { class: "q" }, p.question),
            h("span", { class: "meta" }, plural(p.total_votes, "vote"), p.closed ? h("span", { class: "badge" }, "closed") : null),
          ),
        ),
      );
    }
  } catch (e) {
    list.replaceChildren(h("li", { class: "muted" }, "Could not load polls."));
    notice(e.message);
  }
}

function homePage() {
  const options = $("#options");
  options.append(optionInput(), optionInput(), optionInput());
  $("#add-option").addEventListener("click", () => {
    if (options.children.length < 6) options.append(optionInput());
  });
  $("#admin-token").value = adminToken.get();

  $("#create-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    notice(null);
    const question = $("#question").value.trim();
    const opts = [...document.querySelectorAll("#options input")].map((i) => i.value.trim()).filter(Boolean);
    const token = $("#admin-token").value.trim();
    if (opts.length < 2) return notice("Give the poll at least two options.");
    try {
      const poll = await api("/api/polls", { method: "POST", body: { question, options: opts }, admin: token });
      adminToken.set(token);
      location.href = `/p/${poll.id}`;
    } catch (e) {
      notice(e.status === 401 ? "That admin token is not right." : e.message);
    }
  });

  loadPolls();
  setInterval(() => document.visibilityState === "visible" && loadPolls(), 10000);
}

// ---- poll page ---------------------------------------------------------------------------
function pollIdFromPath() {
  const m = location.pathname.match(/^\/p\/(\d+)\/?$/);
  return m ? Number(m[1]) : null;
}

function renderPoll(poll, myChoice) {
  const box = $("#poll");
  const voted = myChoice != null;
  const showResults = voted || poll.closed;
  const total = poll.total_votes;

  const items = poll.options.map((o) => {
    const pct = total ? Math.round((o.votes / total) * 100) : 0;
    if (!showResults) {
      return h("li", {}, h("button", { type: "button", class: "choice", onclick: () => castVote(poll, o.id) }, o.label));
    }
    const fill = h("span", { class: "fill" });
    fill.style.width = `${pct}%`; // CSSOM, allowed by a strict style-src 'self' CSP
    return h(
      "li",
      { class: o.id === myChoice ? "result mine" : "result" },
      h("div", { class: "label" }, h("span", {}, o.label), h("span", { class: "num" }, `${pct}% · ${o.votes}`)),
      h("div", { class: "bar" }, fill),
    );
  });

  const parts = [
    h("h1", {}, poll.question),
    h(
      "p",
      { class: "muted small" },
      `${plural(total, "vote")} · created ${when(poll.created_at)}`,
      poll.closed ? h("span", { class: "badge" }, "closed") : null,
    ),
    h("ul", { class: showResults ? "results" : "choices" }, ...items),
    voted ? h("p", { class: "muted small" }, "Your vote is in. Results update live.") : null,
  ];
  box.replaceChildren(...parts.filter(Boolean));
  document.title = `tally · ${poll.question}`;
}

function myVote(pollId) {
  const v = localStorage.getItem(`tally.voted.${pollId}`);
  return v == null ? null : Number(v);
}

async function castVote(poll, optionId) {
  notice(null);
  try {
    const updated = await api(`/api/polls/${poll.id}/votes`, {
      method: "POST",
      body: { option_id: optionId, voter_id: voterId() },
    });
    localStorage.setItem(`tally.voted.${poll.id}`, String(optionId));
    renderPoll(updated, optionId);
  } catch (e) {
    if (e.status === 409 && /already/.test(e.message)) {
      localStorage.setItem(`tally.voted.${poll.id}`, String(optionId));
      return refreshPoll(poll.id);
    }
    notice(e.message);
  }
}

async function refreshPoll(id) {
  try {
    const poll = await api(`/api/polls/${id}`);
    renderPoll(poll, myVote(id));
    $("#live").textContent = `live · updated ${new Date().toLocaleTimeString()}`;
  } catch (e) {
    if (e.status === 404) {
      $("#poll").replaceChildren(h("h1", {}, "Poll not found"), h("p", { class: "muted" }, "It may have been deleted."));
    } else {
      notice(e.message);
    }
  }
}

function pollPage() {
  const id = pollIdFromPath();
  if (id == null) {
    $("#poll").replaceChildren(h("h1", {}, "Poll not found"));
    return;
  }
  refreshPoll(id);
  setInterval(() => document.visibilityState === "visible" && refreshPoll(id), 2000);

  $("#copy-link").addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(location.href);
      $("#copy-link").textContent = "Copied!";
    } catch {
      $("#copy-link").textContent = location.href;
    }
    setTimeout(() => ($("#copy-link").textContent = "Copy link"), 2000);
  });

  $("#admin-token").value = adminToken.get();
  const adminCall = async (path, method, done) => {
    notice(null);
    const token = $("#admin-token").value.trim();
    try {
      await api(path, { method, admin: token });
      adminToken.set(token);
      done();
    } catch (e) {
      notice(e.status === 401 ? "That admin token is not right." : e.message);
    }
  };
  $("#close-poll").addEventListener("click", () => adminCall(`/api/polls/${id}/close`, "POST", () => refreshPoll(id)));
  $("#delete-poll").addEventListener("click", () => {
    if (confirm("Delete this poll and all its votes?")) adminCall(`/api/polls/${id}`, "DELETE", () => (location.href = "/"));
  });
}

// ---- boot --------------------------------------------------------------------------------
document.addEventListener("DOMContentLoaded", () => {
  footer();
  if (document.body.dataset.page === "home") homePage();
  if (document.body.dataset.page === "poll") pollPage();
});
