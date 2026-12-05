// @ts-check
// tamra web app — design record 015. No build step: this file is what is
// type-checked in CI and what the browser runs. Model output is only ever
// inserted as text, never as HTML.

/** @typedef {{marker:number, document_id:string, document_title:string, page_from:number|null, char_start:number, char_end:number}} Citation */
/** @typedef {{id:string, role:string, content:string, outcome:string|null, retrieval_report:any, citations:Citation[]}} Message */

const view = /** @type {HTMLElement} */ (document.getElementById("view"));

/** @param {string} tag @param {Record<string, any>} [props] @param {(Node|string)[]} [children] */
function el(tag, props = {}, children = []) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, String(value));
  }
  for (const child of children) node.append(child);
  return node;
}

/** @param {string} path @param {RequestInit} [init] */
async function api(path, init = {}) {
  const response = await fetch(path, { credentials: "same-origin", ...init });
  if (response.status === 401) { location.hash = "#/login"; throw new Error("login required"); }
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail ? JSON.stringify(body.detail) : response.statusText);
  }
  return response.status === 204 ? null : response.json();
}

/** Parse a server-sent-events stream from a fetch response body.
 * @param {Response} response @param {(name:string, data:any) => void} onEvent */
async function readEvents(response, onEvent) {
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let cut;
    while ((cut = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, cut);
      buffer = buffer.slice(cut + 2);
      const name = /^event: (.*)$/m.exec(block)?.[1] ?? "message";
      const data = /^data: (.*)$/m.exec(block)?.[1];
      if (data) onEvent(name, JSON.parse(data));
    }
  }
}

// ---------------------------------------------------------------- viewer --
// The interaction issue #20 names: a chip opens the source at the cited page
// with the stored span highlighted. Nothing here searches for the text.

/** @param {Citation} citation */
async function openSource(citation) {
  const artifact = await api(`/api/v1/documents/${citation.document_id}/text`);
  const pages = /** @type {[number, number][]} */ (artifact.pages);
  const index = Math.max(0, pages.findIndex(([s, e]) => citation.char_start >= s && citation.char_start < e));
  const [start, end] = pages[index];
  const from = Math.max(start, citation.char_start), to = Math.min(end, citation.char_end);
  const body = /** @type {HTMLElement} */ (document.getElementById("viewer-body"));
  const mark = el("mark", {}, [artifact.text.slice(from, to)]);
  body.replaceChildren(artifact.text.slice(start, from), mark, artifact.text.slice(to, end));
  document.getElementById("viewer-title").textContent = `[${citation.marker}] ${artifact.title}`;
  document.getElementById("viewer-meta").textContent =
    `page ${index + 1} of ${pages.length} · characters ${citation.char_start}–${citation.char_end} · ${artifact.parser_version}`;
  document.getElementById("viewer").hidden = false;
  mark.scrollIntoView({ block: "center", behavior: "smooth" });
}

document.getElementById("viewer-close").addEventListener("click", () => {
  document.getElementById("viewer").hidden = true;
});

// ------------------------------------------------------------------ chat --

/** An abstention is a result, not an error: show what was searched (record 003). */
function abstention(/** @type {Message} */ message) {
  const report = message.retrieval_report ?? {};
  const gate1 = report.gate_1 ?? {};
  const byGate = report.gate === "gate_1"
    ? `Gate 1: no passage reached the relevance floor (best cosine ${fmt(gate1.best_cosine)} < floor ${gate1.floor}). The model was not called.`
    : report.gate_2?.declined
      ? "Gate 2: the model said the passages do not contain the answer."
      : "Gate 2: the model's answer cited none of the passages it was given, so it was not shown.";
  const rows = (report.near_misses ?? []).map((/** @type {any} */ m) =>
    el("tr", {}, [el("td", {}, [fmt(m.cosine)]), el("td", {}, [m.document_title]), el("td", {}, [m.excerpt])]));
  return el("div", { class: "abstain" }, [
    el("h3", {}, ["Not answered — " + message.content]),
    el("div", {}, [byGate]),
    el("div", { class: "muted" }, [`Documents in scope: ${report.documents_in_scope ?? "?"}`]),
    el("div", { class: "tokens" }, ["Searched for: ", ...(report.query?.terms ?? []).map((/** @type {string} */ t) => el("span", {}, [t]))]),
    rows.length ? el("table", {}, [el("tr", {}, [el("th", {}, ["cosine"]), el("th", {}, ["document"]), el("th", {}, ["nearest passage"])]), ...rows]) : "",
  ]);
}

/** @param {number|null|undefined} x */
function fmt(x) { return typeof x === "number" ? x.toFixed(3) : "—"; }

/** @param {Citation} c */
function chip(c) {
  return el("button", { class: "chip", type: "button", title: c.document_title, onclick: () => openSource(c) }, [`[${c.marker}]`]);
}

/** @param {HTMLElement} box @param {Message} message */
function renderAnswer(box, message) {
  if (message.outcome && message.outcome !== "answered") { box.replaceChildren(abstention(message)); return; }
  const parts = message.content.split(/(\[\d+\])/);
  const byMarker = new Map(message.citations.map((c) => [c.marker, c]));
  const text = el("div", { class: "answer" }, parts.map((part) => {
    const m = /^\[(\d+)\]$/.exec(part);
    return m && byMarker.has(Number(m[1])) ? chip(byMarker.get(Number(m[1]))) : part;
  }));
  const sources = el("div", { class: "cites" }, message.citations.map((c) =>
    el("div", { class: "muted" }, [chip(c), ` ${c.document_title} · page ${c.page_from ?? "?"}`])));
  box.replaceChildren(text, sources);
}

/** @param {URLSearchParams} params */
async function chatView(params) {
  // #/chat?session=<id> opens a saved conversation; &source=1 opens its first citation.
  let sessionId = params.get("session") ?? localStorage.getItem("tamra.session");
  const log = el("div");
  const input = /** @type {HTMLInputElement} */ (el("input", { type: "text", placeholder: "ถามเกี่ยวกับข้อบังคับ เช่น มหาวิทยาลัยศิลาทองเก็บค่าปรับลงทะเบียนล่าช้าวันละเท่าไร", "aria-label": "Question" }));
  const send = /** @type {HTMLButtonElement} */ (el("button", { class: "primary", type: "submit" }, ["Ask"]));
  const fresh = el("button", { type: "button", onclick: () => { localStorage.removeItem("tamra.session"); route(); } }, ["New chat"]);
  const form = el("form", { class: "ask", onsubmit: (/** @type {Event} */ e) => { e.preventDefault(); ask(); } }, [input, send, fresh]);
  view.replaceChildren(el("h2", {}, ["Ask the regulations"]),
    el("p", { class: "muted" }, ["Every claim cites a passage. If nothing in the corpus supports an answer, tamra says so and shows what it searched."]),
    form, log);

  if (sessionId) {
    try {
      const detail = await api(`/api/v1/chat/sessions/${sessionId}`);
      for (let i = 0; i < detail.messages.length; i += 2) {
        const box = el("div");
        log.append(el("div", { class: "card" }, [el("div", { class: "turn-q" }, [detail.messages[i].content]), box]));
        if (detail.messages[i + 1]) renderAnswer(box, detail.messages[i + 1]);
      }
      const cited = detail.messages.filter((/** @type {Message} */ m) => m.citations?.length).pop();
      if (params.get("source") === "1" && cited) openSource(cited.citations[0]);
    } catch { localStorage.removeItem("tamra.session"); sessionId = null; }
  }

  // A question can be linked: #/chat?q=…, and &source=1 opens the first citation.
  if (params.get("q")) { input.value = params.get("q"); await ask(); }

  async function ask() {
    const question = input.value.trim();
    if (!question) return;
    send.disabled = true;
    if (!sessionId) {
      sessionId = (await api("/api/v1/chat/sessions", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })).id;
      localStorage.setItem("tamra.session", sessionId);
    }
    const box = el("div", { class: "answer muted" }, ["Searching…"]);
    log.prepend(el("div", { class: "card" }, [el("div", { class: "turn-q" }, [question]), box]));
    input.value = "";
    try {
      const response = await fetch(`/api/v1/chat/sessions/${sessionId}/ask`, {
        method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
        body: JSON.stringify({ question }),
      });
      if (!response.ok) throw new Error(response.statusText);
      let streamed = "";
      await readEvents(response, (name, data) => {
        if (name === "retrieval") box.textContent = data.gate === "gate_1" ? "" : "Reading the passages…";
        else if (name === "token") { streamed += data.text; box.className = "answer"; box.textContent = streamed; }
        else if (name === "done") {
          box.className = ""; renderAnswer(box, data);
          if (params.get("source") === "1" && data.citations?.length) openSource(data.citations[0]);
        }
        else if (name === "error") { box.className = "error"; box.textContent = "The generator is unavailable: " + data.detail; }
      });
    } catch (error) {
      box.className = "error"; box.textContent = String(error);
    } finally { send.disabled = false; }
  }
}

// ---------------------------------------------------------------- upload --

async function uploadView() {
  const file = /** @type {HTMLInputElement} */ (el("input", { type: "file", accept: ".pdf,.md,.txt" }));
  const bar = /** @type {HTMLProgressElement} */ (el("progress", { max: 100, value: 0 }));
  const status = el("div", { class: "muted" }, ["PDF, Markdown, or plain text."]);
  const go = el("button", { class: "primary", type: "button", onclick: async () => {
    const chosen = file.files?.[0];
    if (!chosen) return;
    const type = chosen.type || (chosen.name.endsWith(".md") ? "text/markdown" : "text/plain");
    try {
      const result = await api("/api/v1/documents", { method: "POST", body: chosen,
        headers: { "Content-Type": type, "X-Filename": chosen.name } });
      if (!result.created) { status.textContent = `Already indexed: ${result.document.title} (${result.document.status})`; return; }
      const events = new EventSource(`/api/v1/jobs/${result.job.id}/events`);
      const show = (/** @type {MessageEvent} */ e) => {
        const job = JSON.parse(e.data);
        bar.value = job.progress;
        status.textContent = `${job.state} · ${job.stage ?? ""}${job.error_detail ? " · " + job.error_detail : ""}`;
      };
      events.addEventListener("progress", show);
      events.addEventListener("done", (e) => { show(/** @type {MessageEvent} */ (e)); events.close(); });
    } catch (error) { status.textContent = String(error); }
  } }, ["Upload"]);
  view.replaceChildren(el("h2", {}, ["Upload a document"]), el("div", { class: "card" }, [file, " ", go, el("p"), bar, status]));
}

// ------------------------------------------------------------- documents --

async function documentsView() {
  const page = await api("/api/v1/documents?limit=100");
  const rows = page.items.map((/** @type {any} */ d) => el("tr", {}, [
    el("td", {}, [d.title]),
    el("td", { class: `status-${d.status}` }, [d.status + (d.job?.error_detail ? ` — ${d.job.error_detail}` : "")]),
    el("td", {}, [String(d.page_count ?? "—")]),
    el("td", {}, [d.status === "ready"
      ? el("button", { type: "button", class: "chip", onclick: () => openSource({ marker: 0, document_id: d.id, document_title: d.title, page_from: 1, char_start: 0, char_end: 0 }) }, ["preview"])
      : ""]),
  ]));
  view.replaceChildren(el("h2", {}, [`Documents (${page.total})`]),
    el("table", { class: "docs" }, [el("tr", {}, ["Title", "Status", "Pages", ""].map((h) => el("th", {}, [h]))), ...rows]));
}

// ----------------------------------------------------------------- login --

async function loginView() {
  const email = /** @type {HTMLInputElement} */ (el("input", { type: "email", placeholder: "email" }));
  const password = /** @type {HTMLInputElement} */ (el("input", { type: "password", placeholder: "password (8+ characters)" }));
  const name = /** @type {HTMLInputElement} */ (el("input", { type: "text", placeholder: "display name (signup only)" }));
  const message = el("div", { class: "error" });
  const submit = (/** @type {string} */ path) => async () => {
    try {
      const body = path.endsWith("signup") ? { email: email.value, password: password.value, display_name: name.value || email.value }
        : { email: email.value, password: password.value };
      await api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      await refreshWho(); location.hash = "#/chat";
    } catch (error) { message.textContent = String(error); }
  };
  view.replaceChildren(el("h2", {}, ["Log in"]), el("div", { class: "card" }, [
    email, el("p"), password, el("p"), name, el("p"),
    el("button", { class: "primary", type: "button", onclick: submit("/api/v1/auth/login") }, ["Log in"]), " ",
    el("button", { type: "button", onclick: submit("/api/v1/auth/signup") }, ["Sign up"]), message]));
}

async function refreshWho() {
  const me = await api("/api/v1/auth/me");
  document.getElementById("whoami").textContent = me.user ? me.user.display_name : "";
  document.getElementById("nav-login").hidden = !me.auth_required;
  return me;
}

/** @type {Record<string, (params: URLSearchParams) => Promise<void>>} */
const routes = { "#/chat": chatView, "#/upload": uploadView, "#/documents": documentsView, "#/login": loginView };

async function route() {
  const [path, query = ""] = location.hash.split("?");
  const hash = routes[path] ? path : "#/chat";
  for (const a of document.querySelectorAll("nav a")) a.classList.toggle("active", a.getAttribute("href") === hash);
  try { await routes[hash](new URLSearchParams(query)); } catch (error) { view.replaceChildren(el("p", { class: "error" }, [String(error)])); }
}

window.addEventListener("hashchange", route);
refreshWho().then((me) => { if (me.auth_required && !me.user) location.hash = "#/login"; route(); });
