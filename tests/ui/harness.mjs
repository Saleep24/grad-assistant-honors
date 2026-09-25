import { readFileSync } from "fs";
import { fileURLToPath } from "url";
import { dirname, join } from "path";

const __dir = dirname(fileURLToPath(import.meta.url));
const html = readFileSync(
  join(__dir, "..", "..", "src", "grad_assistant", "api", "static", "index.html"),
  "utf8"
);
const script = html.match(/<script>([\s\S]*)<\/script>/)[1];

global.window = { matchMedia: () => ({ matches: false }) };
// Evaluate the vendored renderer libraries the page loads via script tags
const vendorDir = join(__dir, "..", "..", "src", "grad_assistant", "api", "static", "vendor");
for (const lib of ["marked.min.js", "purify.min.js"]) {
  new Function(readFileSync(join(vendorDir, lib), "utf8")).call(globalThis);
}
if (typeof globalThis.marked === "undefined") throw new Error("marked did not load");
if (typeof globalThis.DOMPurify === "undefined") throw new Error("DOMPurify did not load");
// Canned response captured from a real /api/chat round trip.
const realResp = {
  answer: "Based on the provided context, **CSC 898** is the doctoral **Dissertation** course at the University of Southern Mississippi.",
  sources: ["https://catalog.usm.edu/index.php?catoid=39"],
  confidence: 0.8,
  conversation_id: "harness-conversation",
  answer_id: "harness-answer",
};

const storage = {};
global.localStorage = {
  getItem: (k) => (k in storage ? storage[k] : null),
  setItem: (k, v) => { storage[k] = String(v); },
  removeItem: (k) => { delete storage[k]; },
};

class El {
  constructor(tag = "div") {
    this.tagName = tag.toUpperCase();
    this.nodeType = 1;
    this.children = [];
    this._html = "";
    this.className = "";
    this.textContent = "";
    this.scrollTop = 0;
    this.scrollHeight = 0;
    this.clientHeight = 0;
    this.hidden = false;
    this.value = "";
    this.disabled = false;
    this.parent = null;
    this._qs = {};
    this.attrs = {};
    this.dataset = {};
    this.style = {};
    this.removed = false;
  }
  set innerHTML(h) { this._html = h; }
  get innerHTML() { return this._html; }
  appendChild(c) { this.children.push(c); c.parent = this; return c; }
  querySelector(sel) {
    if (!this._qs[sel]) this._qs[sel] = new El("span");
    return this._qs[sel];
  }
  querySelectorAll(sel) {
    return this.children.filter(c => c.tagName === sel.toUpperCase());
  }
  setAttribute(k, v) { this.attrs[k] = v; }
  remove() {
    this.removed = true;
    if (this.parent) this.parent.children = this.parent.children.filter(c => c !== this);
  }
  addEventListener(type, fn) { (this.listeners ??= {})[type] = fn; }
  click() { this.clicked = true; this.listeners?.click?.({ preventDefault() {} }); }
  focus() { this.focused = true; }
  select() {}
  requestSubmit() { this.listeners?.submit?.({ preventDefault() {} }); }
}

const HKEY = "grad-assistant:conversations";
const ids = freshIds();

ids["theme-toggle"] = new El("button");
const document = {
  documentElement: new El("html"),
  getElementById: (id) => (ids[id] && !ids[id].removed ? ids[id] : null),
  createElement: (tag) => new El(tag),
};

let fetchCalls = [];
const fetch = async (url, opts) => {
  fetchCalls.push({ url, body: JSON.parse(opts.body) });
  await new Promise(r => setTimeout(r, 4200)); // let one loader stage advance
  return { ok: true, json: async () => realResp };
};

const fn = new Function("document", "fetch", script);
fn(document, fetch);

const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const msgs = ids.messages;
const assert = (cond, name) => {
  console.log((cond ? "PASS" : "FAIL") + "  " + name);
  if (!cond) process.exitCode = 1;
};
const isStopState = (btn) => btn.attrs["aria-label"] === "Stop response" && btn.dataset.streaming === "true";
const isSendState = (btn) => btn.attrs["aria-label"] === "Send message" && btn.dataset.streaming === undefined;

// --- Test 0: static identity structure ---
assert(!html.includes("body::before") && !html.includes("--ribbon-h"), "gold top ribbon removed");
assert(!/<img\b/.test(html), "no image elements, mark is inline svg");
assert(html.includes('<symbol id="mark"'), "brand mark symbol defined");
assert(html.split('<use href="#mark"').length - 1 === 2, "mark used in header and empty state");
assert(html.includes('class="brand-mark"') && html.includes('class="empty-mark"'), "header and hero carry the mark");
assert(html.includes('<p class="school">The University of Southern Mississippi</p>'), "empty state names the university");
assert(/rel="icon" href="data:image\/svg\+xml,[^"]*M32 6L/.test(html), "favicon regenerated from the mark geometry");

// --- Test 1: submit flow with real API data ---
ids.input.value = "What is CSC 898?";
ids.composer.listeners.submit({ preventDefault() {} });

await sleep(150);
assert(ids["empty-state"].removed, "empty state removed on first question");
const userMsg = msgs.children.find(c => c.className === "message user");
assert(userMsg && userMsg.textContent === "What is CSC 898?", "user message rendered as textContent (no HTML injection path)");
const working = msgs.children.find(c => c.className === "working");
assert(!!working, "staged loader appears while waiting");
const label = working.querySelector(".working-label");
assert(label.textContent === "Searching the Graduate Bulletin…", "loader starts at stage 1");
assert(isStopState(ids.send), "send button enters stop state during request");

await sleep(3900); // past the 3800ms stage timer
assert(label.textContent === "Reading the most relevant sections…", "loader advances to stage 2");

await sleep(700); // fetch resolves at ~4200ms
assert(working.removed, "loader removed when answer arrives");
const stageAtRemove = label.textContent;
await sleep(4000);
assert(label.textContent === stageAtRemove, "stage timer cleared on remove (no zombie interval)");

const aMsg = msgs.children.find(c => c.className === "message assistant");
assert(!!aMsg, "assistant message rendered");
assert(aMsg.innerHTML.includes("<strong>CSC 898</strong>"), "markdown bold rendered from real answer");
const panel1 = aMsg.children.find(c => c.className === "sources");
assert(!!panel1, "sources panel attached");
const chips1 = panel1 && panel1.children.find(c => c.className === "cite-chips");
const det1 = panel1 && panel1.children.find(c => c.className === "sources-details");
assert(!!chips1 && chips1.innerHTML.includes('href="https://catalog.usm.edu/index.php?catoid=39"'), "citation chip links to real catalog URL");
assert(!!det1 && det1.tagName === "DETAILS" && det1.innerHTML.includes("<summary>Sources</summary>"), "collapsible sources details present");
assert(!!det1 && det1.innerHTML.includes("catalog.usm.edu"), "source listed in the details panel");
assert(!!det1 && det1.innerHTML.includes("80%"), "confidence 80% shown");
assert(!!det1 && det1.innerHTML.includes("width:80%"), "confidence meter filled to 80%");
assert(isSendState(ids.send), "button back to send state after response");
assert(fetchCalls[0].url === "/api/chat/stream" && fetchCalls[0].body.message === "What is CSC 898?", "API contract: POST /api/chat/stream {message}");

// --- Test 1b: action row on the assistant reply ---
const actRow = aMsg.children.find(c => c.className === "actions");
assert(!!actRow, "action row attached to assistant reply");
const actBtns = actRow ? actRow.children.filter(c => c.tagName === "BUTTON") : [];
assert(actBtns.length === 5, "copy, regenerate, thumbs, and report buttons present");
const [copyBtn, regenBtn, upBtn, downBtn, reportBtn] = actBtns;
assert(copyBtn.attrs["aria-label"] === "Copy answer" && copyBtn.title === "Copy answer", "copy button has aria label and tooltip");
assert(regenBtn.attrs["aria-label"] === "Regenerate answer", "regenerate button has aria label");
assert(copyBtn.innerHTML.includes("<svg") && regenBtn.innerHTML.includes("<svg"), "action buttons use inline svg icons");
assert(reportBtn.hidden === true, "report option hidden until thumbs down");
const noteEl = actRow.children.find(c => c.tagName === "SPAN");

// copy writes the answer text through the clipboard API
// node 22 ships a getter-only global navigator, so redefine it
const setNavigator = (v) => Object.defineProperty(globalThis, "navigator", { value: v, configurable: true, writable: true });
const copied = [];
setNavigator({ clipboard: { writeText: async (t) => { copied.push(t); } } });
copyBtn.listeners.click();
await sleep(50);
assert(copied.length === 1 && copied[0] === realResp.answer, "copy writes the answer text to the clipboard");
assert(noteEl && noteEl.textContent === "Copied", "copy shows a brief Copied note");
await sleep(1700);
assert(noteEl.textContent === "", "Copied note clears itself");

// thumbs down posts down, then reveals report as incorrect
const beforeDown = fetchCalls.length;
downBtn.listeners.click();
await sleep(4400);
const downCall = fetchCalls[fetchCalls.length - 1];
assert(fetchCalls.length === beforeDown + 1 && downCall.url === "/api/feedback", "thumbs down POSTs to /api/feedback");
assert(downCall.body.answer_id === "harness-answer" && downCall.body.verdict === "down", "thumbs down carries answer_id and verdict down");
assert(upBtn.disabled === true && downBtn.disabled === true, "both thumbs disabled after voting");
assert(reportBtn.hidden === false, "report option revealed after thumbs down");
assert(noteEl.textContent.includes("Thanks"), "confirmation note shown after thumbs down");
reportBtn.listeners.click();
await sleep(4400);
const repCall = fetchCalls[fetchCalls.length - 1];
assert(repCall.url === "/api/feedback" && repCall.body.verdict === "incorrect", "report posts a second verdict incorrect");
assert(reportBtn.hidden === true, "report option hides after reporting");

// --- Test 1c: edit affordance on the user message ---
const editBtn = userMsg ? userMsg.children.find(c => c.tagName === "BUTTON") : null;
assert(!!editBtn && editBtn.attrs["aria-label"] === "Edit message", "edit button attached to user message");
ids.input.scrollHeight = 48;
editBtn.listeners.click();
assert(ids.input.value === "What is CSC 898?", "edit puts the message text back in the composer");
assert(ids.input.style.height === "48px", "edit auto-grows the composer");
assert(ids.input.focused === true, "edit focuses the composer");
assert(ids.send.disabled === false, "send enabled after edit fills the composer");
ids.input.value = "";

// --- Test 1d: regenerate re-asks the original question ---
const beforeRegen = fetchCalls.length;
const msgCountBefore = msgs.children.length;
regenBtn.listeners.click();
await sleep(100);
const regenCall = fetchCalls[fetchCalls.length - 1];
assert(fetchCalls.length === beforeRegen + 1 && regenCall.url === "/api/chat/stream" && regenCall.body.message === "What is CSC 898?", "regenerate re-asks the original question");
assert(!("conversation_id" in regenCall.body), "regenerate sends no conversation_id");
regenBtn.listeners.click();
await sleep(50);
assert(fetchCalls.length === beforeRegen + 1, "regenerate ignored while a request is active");
await sleep(4400);
assert(msgs.children.indexOf(aMsg) !== -1 && msgs.children.length === msgCountBefore + 2, "regenerate appends a fresh exchange, history kept");
const answersAfterRegen = msgs.children.filter(c => c.className === "message assistant");
assert(answersAfterRegen.length === 2, "old answer stays after regenerate");

// thumbs up on the regenerated answer
const row2 = answersAfterRegen[1].children.find(c => c.className === "actions");
const btns2 = row2 ? row2.children.filter(c => c.tagName === "BUTTON") : [];
const beforeUp = fetchCalls.length;
btns2[2].listeners.click();
await sleep(4400);
const upCall = fetchCalls[fetchCalls.length - 1];
assert(fetchCalls.length === beforeUp + 1 && upCall.url === "/api/feedback" && upCall.body.verdict === "up" && upCall.body.answer_id === "harness-answer", "thumbs up posts verdict up with answer_id");
assert(btns2[2].disabled === true && btns2[3].disabled === true, "thumbs disabled after thumbs up");
assert(row2.children.find(c => c.tagName === "SPAN").textContent.includes("Thanks"), "thumbs up shows a Thanks note");

// --- Test 2: suggestion chip click behavior preserved ---
const before = fetchCalls.length;
ids.suggestions.listeners.click({ target: { tagName: "BUTTON", dataset: { q: "How do I apply for a master's degree?" } } });
await sleep(150);
assert(fetchCalls.length === before + 1 && fetchCalls.at(-1).body.message === "How do I apply for a master's degree?", "chip click fills input and submits");
await sleep(4500);

// --- Test 3: Enter-to-send handler preserved ---
const beforeEnter = fetchCalls.length;
ids.input.value = "enter test";
let prevented = false;
ids.input.listeners.keydown({ key: "Enter", shiftKey: false, preventDefault() { prevented = true; } });
await sleep(150);
assert(prevented && fetchCalls.length === beforeEnter + 1, "Enter sends, preventDefault called");
ids.input.listeners.keydown({ key: "Enter", shiftKey: true, preventDefault() { prevented = "SHOULD NOT"; } });
assert(prevented !== "SHOULD NOT", "Shift+Enter does not send");
await sleep(4500);

// --- Test 4: XSS safety through the render path ---
const evil = new El();
ids.messages.appendChild(evil);
// reach renderMarkdown indirectly: simulate a malicious answer via fetch
fetchCalls = [];
const evilResp = {
  answer: "<img src=x onerror=alert(1)> **bold** and <script>bad<\/script>",
  sources: ['https://catalog.usm.edu/"><script>x<\/script>'],
  confidence: 0.5,
};
const fetch2 = async () => ({ ok: true, json: async () => evilResp });
const ids2 = freshIds();
const doc2 = mkDoc(ids2);
new Function("document", "fetch", script)(doc2, fetch2);
ids2.input.value = "xss probe";
ids2.composer.listeners.submit({ preventDefault() {} });
await sleep(200);
const evilMsg = ids2.messages.children.find(c => c.className === "message assistant");
assert(evilMsg && !evilMsg.innerHTML.includes("<img"), "HTML in answer is escaped");
assert(evilMsg && !evilMsg.innerHTML.includes("<script>"), "script tag in answer is escaped");
assert(evilMsg && !/<[^>]*onerror/i.test(evilMsg.innerHTML), "onerror payload never lands inside a tag");
const evilPanel = evilMsg.children.find(c => c.className === "sources");
const evilChips = evilPanel && evilPanel.children.find(c => c.className === "cite-chips");
const evilDet = evilPanel && evilPanel.children.find(c => c.className === "sources-details");
assert(evilChips && !evilChips.innerHTML.includes('"><script>'), "malicious source URL escaped in chip href");
assert(evilDet && !evilDet.innerHTML.includes('"><script>'), "malicious source URL escaped in source list");

console.log("done");

// --- Test 5: server error path ---
function freshIds() {
  delete storage[HKEY]; // each instance boots with no stored conversations
  const m = { messages: new El(), input: new El("textarea"), send: new El("button"),
    composer: new El("form"), "jump-latest": new El("button"),
    "empty-state": new El(), suggestions: new El(),
    sidebar: new El("aside"), "conv-list": new El("nav"), "new-chat": new El("button"),
    "clear-history": new El("button"),
    "sidebar-toggle": new El("button"), scrim: new El(), main: new El(),
    "export-btn": new El("button") };
  m["empty-state"].appendChild(m.suggestions);
  m.messages.appendChild(m["empty-state"]);
  return m;
}
// Each sidebar entry is a row: [open button, rename button, delete button]
function convRow(m, i) { return m["conv-list"].children[i]; }
function convBtn(m, i) { return convRow(m, i).children[0]; }
function mkDoc(m) {
  return { documentElement: new El("html"), getElementById: (id) => (m[id] && !m[id].removed ? m[id] : null), createElement: (t) => new El(t) };
}
const ids5 = freshIds();
const doc5 = { documentElement: new El("html"), getElementById: (id) => (ids5[id] && !ids5[id].removed ? ids5[id] : null), createElement: (t) => new El(t) };
const fetch5 = async () => ({ ok: false, status: 500, text: async () => "boom" });
new Function("document", "fetch", script)(doc5, fetch5);
ids5.input.value = "err test";
ids5.composer.listeners.submit({ preventDefault() {} });
await sleep(200);
const errMsg = ids5.messages.children.find(c => c.className === "message error");
assert(!!errMsg, "server error renders an error message");
assert(errMsg.textContent.includes("server error 500"), "error names the status code");
assert(errMsg.textContent.includes("graduatestudies@usm.edu"), "error gives a next step");
assert(!errMsg.textContent.includes("boom"), "raw server body not shown to user");
assert(isSendState(ids5.send), "button back to send state after server error");

// --- Test 6: network failure path ---
const ids6 = freshIds();
const doc6 = { documentElement: new El("html"), getElementById: (id) => (ids6[id] && !ids6[id].removed ? ids6[id] : null), createElement: (t) => new El(t) };
const fetch6 = async () => { throw new Error("offline"); };
new Function("document", "fetch", script)(doc6, fetch6);
ids6.input.value = "net test";
ids6.composer.listeners.submit({ preventDefault() {} });
await sleep(200);
const netMsg = ids6.messages.children.find(c => c.className === "message error");
assert(!!netMsg && netMsg.textContent.includes("Check your connection"), "network error explains and directs");
assert(isSendState(ids6.send), "button back to send state after network error");

// --- Test 7: empty answer fallback ---
const ids7 = freshIds();
const doc7 = { documentElement: new El("html"), getElementById: (id) => (ids7[id] && !ids7[id].removed ? ids7[id] : null), createElement: (t) => new El(t) };
const fetch7 = async () => ({ ok: true, json: async () => ({ answer: "", sources: [], confidence: null }) });
new Function("document", "fetch", script)(doc7, fetch7);
ids7.input.value = "empty test";
ids7.composer.listeners.submit({ preventDefault() {} });
await sleep(200);
const emptyMsg = ids7.messages.children.find(c => c.className === "message assistant");
assert(!!emptyMsg && emptyMsg.innerHTML.includes("Try rephrasing"), "empty answer gets honest fallback text");
const emptyActs = emptyMsg && emptyMsg.children.find(c => c.className === "actions");
const emptyBtns = emptyActs ? emptyActs.children.filter(c => c.tagName === "BUTTON") : [];
assert(emptyBtns.length === 2, "answer without answer_id gets copy and regenerate but no thumbs");
assert(!emptyMsg.children.some(c => c.className === "sources"), "no sources panel when sources are empty and confidence is null");

// --- Test 7b: copy falls back to execCommand when the clipboard API is missing ---
const savedNav = global.navigator;
setNavigator(undefined);
const ids8 = freshIds();
const doc8 = { documentElement: new El("html"), body: new El("body"), getElementById: (id) => (ids8[id] && !ids8[id].removed ? ids8[id] : null), createElement: (t) => new El(t) };
let execText = null;
doc8.execCommand = () => { execText = doc8.body.children[0] && doc8.body.children[0].value; return true; };
const fetch8 = async () => ({ ok: true, json: async () => realResp });
new Function("document", "fetch", script)(doc8, fetch8);
ids8.input.value = "fallback copy";
ids8.composer.listeners.submit({ preventDefault() {} });
await sleep(200);
const fbMsg = ids8.messages.children.find(c => c.className === "message assistant");
const fbActs = fbMsg.children.find(c => c.className === "actions");
fbActs.children.filter(c => c.tagName === "BUTTON")[0].listeners.click();
await sleep(50);
assert(execText === realResp.answer, "fallback copy path uses a temporary textarea and execCommand");
assert(doc8.body.children.length === 0, "temporary textarea removed after fallback copy");
setNavigator(savedNav);
console.log("copy tests done");

// --- Test 8: theme toggle ---
assert(document.documentElement.dataset.theme === "light", "defaults to light when system is light");
const tBtn = ids["theme-toggle"];
tBtn.listeners.click();
assert(document.documentElement.dataset.theme === "dark", "toggle switches to dark");
assert(global.localStorage.getItem("theme") === "dark", "choice persisted to localStorage");
tBtn.listeners.click();
assert(document.documentElement.dataset.theme === "light", "toggle switches back to light");
console.log("theme tests done");

// --- Test 9: SSE streaming path ---
function sseBody(blocks, delayMs = 0) {
  const encoder = new TextEncoder();
  const frames = blocks.map(b => encoder.encode(b));
  let i = 0;
  return {
    getReader: () => ({
      read: async () => {
        if (delayMs) await sleep(delayMs);
        return i < frames.length ? { value: frames[i++], done: false } : { value: undefined, done: true };
      },
    }),
  };
}
const ids9 = freshIds();
const doc9 = { documentElement: new El("html"), getElementById: (id) => (ids9[id] && !ids9[id].removed ? ids9[id] : null), createElement: (t) => new El(t) };
const finalPayload = JSON.stringify({ answer: "**CSC 898** is Dissertation.", sources: ["https://catalog.usm.edu/index.php?catoid=39#gb-page=41"], confidence: 0.8, conversation_id: "c9", answer_id: "a9", validated: true });
const calls9 = [];
const fetch9 = async (url, opts) => (calls9.push({ url, body: JSON.parse(opts.body) }), {
  ok: true,
  body: sseBody([
    "event: stage\ndata: {\"stage\": \"retrieving\"}\n\n",
    "event: stage\ndata: {\"stage\": \"generating\"}\n\nevent: token\ndata: {\"text\": \"**CSC 898**\"}\n\n",
    "event: token\ndata: {\"text\": \" is Dissertation.\"}\n\nevent: stage\ndata: {\"stage\": \"validating\"}\n\n",
    `event: final\ndata: ${finalPayload}\n\n`,
    "event: token\ndata: {\"text\": \"late frame after final\"}\n\n",
  ], 120),
});
new Function("document", "fetch", script)(doc9, fetch9);
ids9.input.value = "What is CSC 898?";
ids9.composer.listeners.submit({ preventDefault() {} });

// mid-stream: draft node exists with the blinking cursor after the throttled render
await sleep(400);
const draftNode = ids9.messages.children.find(c => c.className === "message assistant");
assert(!!draftNode, "draft node appears while tokens stream");
assert(draftNode && draftNode.innerHTML.includes("stream-cursor"), "streaming cursor shown on the draft");
assert(draftNode && draftNode.innerHTML.includes("Checking against the source…"), "draft keeps the checking-against-source label");
assert(isStopState(ids9.send), "button in stop state while streaming");
assert(ids9.send.disabled === false, "stop button stays clickable while streaming");

// user scrolls up mid-stream: unpin and show the jump-to-latest button
ids9.messages.scrollHeight = 1000;
ids9.messages.clientHeight = 300;
ids9.messages.scrollTop = 100;
ids9.messages.listeners.scroll();
assert(ids9["jump-latest"].hidden === false, "jump-to-latest appears when scrolled up");

await sleep(400);
const streamMsgs = ids9.messages.children.filter(c => c.className === "message assistant");
assert(streamMsgs.length === 1, "one assistant message, no orphaned draft");
const streamMsg = streamMsgs[0];
assert(streamMsg === draftNode && !draftNode.removed, "final renders into the same node as the draft");
assert(streamMsg && streamMsg.innerHTML.includes("<strong>CSC 898</strong>"), "streamed final answer rendered");
assert(streamMsg && !streamMsg.innerHTML.includes("stream-cursor"), "cursor removed on final render");
assert(streamMsg && !streamMsg.innerHTML.includes("late frame"), "frames after final are never rendered");
const streamPanel = streamMsg && streamMsg.children.find(c => c.className === "sources");
const streamChips = streamPanel && streamPanel.children.find(c => c.className === "cite-chips");
const streamDet = streamPanel && streamPanel.children.find(c => c.className === "sources-details");
assert(!!streamDet && streamDet.innerHTML.includes("80%"), "sources panel appended after validation");
assert(!!streamDet && streamDet.innerHTML.includes("USM Graduate Bulletin, page 41"), "page-level citation label rendered");
assert(!!streamChips && streamChips.innerHTML.includes("1 · Bulletin p. 41"), "chip shows compact bulletin page label");
const streamActs = streamMsg && streamMsg.children.find(c => c.className === "actions");
assert(!!streamActs, "action row present on streamed answer");
const streamBtns = streamActs ? streamActs.children.filter(c => c.tagName === "BUTTON") : [];
assert(streamBtns.length === 5, "streamed answer with answer_id gets thumbs and report");
assert(isSendState(ids9.send), "button back to send state after stream completes");
assert(ids9.messages.scrollTop === 100, "no autoscroll while the user is scrolled up");
ids9["jump-latest"].listeners.click();
assert(ids9.messages.scrollTop === 1000, "jump-to-latest scrolls to the bottom");
assert(ids9["jump-latest"].hidden === true, "jump-to-latest hides once re-pinned");
streamBtns[1].listeners.click();
await sleep(50);
assert(calls9.length === 2 && calls9[1].body.message === "What is CSC 898?", "regenerate on a streamed answer re-asks the original question");
assert(!("conversation_id" in calls9[1].body), "streamed regenerate sends no conversation_id");
await sleep(900); // let the regenerated stream finish

// interrupted stream keeps what already streamed instead of deleting it
const ids10 = freshIds();
const doc10 = { documentElement: new El("html"), getElementById: (id) => (ids10[id] && !ids10[id].removed ? ids10[id] : null), createElement: (t) => new El(t) };
const fetch10 = async () => ({ ok: true, body: sseBody(["event: token\ndata: {\"text\": \"partial\"}\n\n"]) });
new Function("document", "fetch", script)(doc10, fetch10);
ids10.input.value = "interrupted";
ids10.composer.listeners.submit({ preventDefault() {} });
await sleep(200);
const keptDraft = ids10.messages.children.find(c => c.className === "message assistant");
assert(!!keptDraft && keptDraft.innerHTML.includes("partial"), "partial draft kept on interruption");
assert(!!keptDraft && keptDraft.innerHTML.includes("Connection interrupted"), "interrupted note shown on kept draft");
const keptActs = keptDraft && keptDraft.children.find(c => c.className === "actions");
assert(!!keptActs && keptActs.children.filter(c => c.tagName === "BUTTON").length === 2, "interrupted partial gets copy and regenerate but no thumbs");
assert(!keptDraft.children.some(c => c.className === "sources"), "no sources panel on interrupted partial");
assert(!ids10.messages.children.some(c => c.className === "message error"), "no error bubble when partial text was kept");
assert(isSendState(ids10.send), "button back to send state after interruption");

// interruption before any token still shows the error bubble
const ids10b = freshIds();
const doc10b = { documentElement: new El("html"), getElementById: (id) => (ids10b[id] && !ids10b[id].removed ? ids10b[id] : null), createElement: (t) => new El(t) };
const fetch10b = async () => ({ ok: true, body: sseBody(["event: stage\ndata: {\"stage\": \"retrieving\"}\n\n"]) });
new Function("document", "fetch", script)(doc10b, fetch10b);
ids10b.input.value = "interrupted early";
ids10b.composer.listeners.submit({ preventDefault() {} });
await sleep(200);
const earlyErr = ids10b.messages.children.find(c => c.className === "message error");
assert(!!earlyErr && earlyErr.textContent.includes("interrupted"), "interruption with no tokens surfaces an error");
assert(!ids10b.messages.children.some(c => c.className === "message assistant"), "no empty assistant bubble on early interruption");

// real server stage events stop the fake stage cycle from overwriting the label
const ids10c = freshIds();
const doc10c = { documentElement: new El("html"), getElementById: (id) => (ids10c[id] && !ids10c[id].removed ? ids10c[id] : null), createElement: (t) => new El(t) };
const fetch10c = async (url, opts) => ({
  ok: true,
  body: {
    getReader: () => {
      let sent = false;
      return { read: () => {
        if (!sent) {
          sent = true;
          return Promise.resolve({ value: new TextEncoder().encode("event: stage\ndata: {\"stage\": \"generating\"}\n\n"), done: false });
        }
        return new Promise((_, reject) => {
          opts.signal.addEventListener("abort", () => {
            const e = new Error("aborted");
            e.name = "AbortError";
            reject(e);
          });
        });
      }};
    },
  },
});
new Function("document", "fetch", script)(doc10c, fetch10c);
ids10c.input.value = "stage label test";
ids10c.composer.listeners.submit({ preventDefault() {} });
await sleep(150);
const workEl = ids10c.messages.children.find(c => c.className === "working");
const workLabel = workEl && workEl.querySelector(".working-label");
assert(!!workLabel && workLabel.textContent === "Writing the answer…", "server stage sets the loader label");
await sleep(3900); // past the fake 3800ms cycle tick
assert(workLabel.textContent === "Writing the answer…", "fake stage cycle stops once real stages arrive");
ids10c.send.listeners.click({ preventDefault() {} });
console.log("stream tests done");

// --- Test 9b: Stop button aborts the stream and keeps the partial draft ---
const ids12 = freshIds();
const doc12 = { documentElement: new El("html"), getElementById: (id) => (ids12[id] && !ids12[id].removed ? ids12[id] : null), createElement: (t) => new El(t) };
let abortFetches = 0;
const calls12 = [];
const fetch12 = async (url, opts) => {
  abortFetches += 1;
  calls12.push({ url, body: JSON.parse(opts.body) });
  const encoder = new TextEncoder();
  let sent = false;
  return {
    ok: true,
    body: {
      getReader: () => ({
        read: () => {
          if (!sent) {
            sent = true;
            return Promise.resolve({ value: encoder.encode("event: token\ndata: {\"text\": \"partial answer\"}\n\n"), done: false });
          }
          // hang until the page aborts via the signal it passed to fetch
          return new Promise((_, reject) => {
            opts.signal.addEventListener("abort", () => {
              const e = new Error("aborted");
              e.name = "AbortError";
              reject(e);
            });
          });
        },
      }),
    },
  };
};
new Function("document", "fetch", script)(doc12, fetch12);
ids12.input.value = "stop me";
ids12.composer.listeners.submit({ preventDefault() {} });
await sleep(200);
assert(isStopState(ids12.send), "button in stop state mid-stream");
ids12.send.listeners.click({ preventDefault() {} });
await sleep(200);
const stoppedMsg = ids12.messages.children.find(c => c.className === "message assistant");
assert(!!stoppedMsg && stoppedMsg.innerHTML.includes("partial answer"), "partial draft text kept after Stop");
assert(!!stoppedMsg && stoppedMsg.innerHTML.includes("Response stopped"), "stopped note shown after Stop");
assert(!ids12.messages.children.some(c => c.className === "message error"), "Stop does not show an error message");
assert(isSendState(ids12.send), "composer back to send state after Stop");
const stoppedActs = stoppedMsg && stoppedMsg.children.find(c => c.className === "actions");
assert(!!stoppedActs, "action row present on stopped partial");
assert(!stoppedMsg.children.some(c => c.className === "sources"), "no sources panel on stopped partial");
const stoppedBtns = stoppedActs ? stoppedActs.children.filter(c => c.tagName === "BUTTON") : [];
assert(stoppedBtns.length === 2, "stopped partial gets copy and regenerate but no thumbs");
assert(stoppedBtns[0].attrs["aria-label"] === "Copy answer" && stoppedBtns[1].attrs["aria-label"] === "Regenerate answer", "stopped partial actions are copy and regenerate");
stoppedBtns[1].listeners.click();
await sleep(100);
assert(abortFetches === 2 && calls12[1].body.message === "stop me" && !("conversation_id" in calls12[1].body), "regenerate on stopped partial re-asks the question fresh");
ids12.send.listeners.click({ preventDefault() {} });
await sleep(100);
ids12.input.value = "follow-up after stop";
ids12.composer.listeners.submit({ preventDefault() {} });
await sleep(100);
assert(abortFetches === 3, "a new question can be sent after Stop");
console.log("stop tests done");

// --- Test 10: full markdown rendering ---
const mdAnswer = [
  "## Deadlines",
  "",
  "| Term | Deadline |",
  "| --- | --- |",
  "| Fall | July 1 |",
  "",
  "1. Apply online",
  "2. Send transcripts",
  "   - unofficial is fine",
  "",
  "> Check the Bulletin.",
  "",
  "Use `CSC 898` for dissertation.",
  "",
  "```python",
  "hours = 3 < 4",
  "```",
  "",
  "[Bulletin](https://catalog.usm.edu/) [bad](javascript:alert(1))",
].join("\n");
const ids11 = freshIds();
const doc11 = { documentElement: new El("html"), getElementById: (id) => (ids11[id] && !ids11[id].removed ? ids11[id] : null), createElement: (t) => new El(t) };
const fetch11 = async () => ({ ok: true, json: async () => ({ answer: mdAnswer, sources: [], confidence: 0.9 }) });
new Function("document", "fetch", script)(doc11, fetch11);
ids11.input.value = "markdown test";
ids11.composer.listeners.submit({ preventDefault() {} });
await sleep(200);
const mdMsg = ids11.messages.children.find(c => c.className === "message assistant");
const mdHtml = mdMsg ? mdMsg.innerHTML : "";
assert(mdHtml.includes('<div class="table-wrap"><table>'), "markdown table renders inside a scrollable wrapper");
assert(mdHtml.includes("<th>Term</th>") && mdHtml.includes("<td>July 1</td>"), "table header and cells rendered");
assert(mdHtml.includes("<h2>Deadlines</h2>"), "heading rendered");
assert(mdHtml.includes("<ol>") && mdHtml.includes("<li>Apply online</li>"), "ordered list rendered");
assert(/<li>Send transcripts<ul>/.test(mdHtml.replace(/\n/g, "")), "nested list rendered inside its parent item");
assert(mdHtml.includes("<blockquote>"), "blockquote rendered");
assert(mdHtml.includes("<code>CSC 898</code>"), "inline code rendered");
assert(/<pre><code class="language-python">/.test(mdHtml), "fenced code block renders as pre code");
assert(mdHtml.includes("3 &lt; 4"), "code block content stays escaped");
assert(mdHtml.includes('<a href="https://catalog.usm.edu/" target="_blank" rel="noopener">Bulletin</a>'), "links open in a new tab with noopener");
assert(!mdHtml.includes("javascript:"), "javascript: link href dropped");
console.log("markdown tests done");

// --- Test 10b: inline [n] citation markers become superscript source links ---
const citeAnswer = [
  "The deadline is July 1 [1] and the fee is $60 [2][9].",
  "",
  "Use `hours[1]` in code and see [7] too.",
  "",
  "```python",
  "arr[2] = 5",
  "```",
].join("\n");
const idsC = freshIds();
const docC = mkDoc(idsC);
const citeSources = [
  "https://catalog.usm.edu/index.php?catoid=39#gb-page=12",
  "https://www.usm.edu/graduate-school/index.php",
];
const fetchC = async () => ({ ok: true, json: async () => ({ answer: citeAnswer, sources: citeSources, confidence: 0.8, conversation_id: "c-c", answer_id: "a-c" }) });
new Function("document", "fetch", script)(docC, fetchC);
idsC.input.value = "citation markers";
idsC.composer.listeners.submit({ preventDefault() {} });
await sleep(200);
const citeMsg = idsC.messages.children.find(c => c.className === "message assistant");
const citeHtml = citeMsg ? citeMsg.innerHTML : "";
assert(citeHtml.includes('<sup class="cite-ref"><a href="https://catalog.usm.edu/index.php?catoid=39#gb-page=12" target="_blank" rel="noopener" title="USM Graduate Bulletin, page 12">1</a></sup>'), "[1] becomes a superscript link to source 1");
assert(citeHtml.includes('href="https://www.usm.edu/graduate-school/index.php"') && citeHtml.includes(">2</a></sup>"), "[2] becomes a superscript link to source 2");
assert(citeHtml.includes("[9]") && !citeHtml.includes(">9</a>"), "out-of-range [9] stays plain text");
assert(citeHtml.includes("[7]") && !citeHtml.includes(">7</a>"), "out-of-range [7] outside code stays plain text");
assert(citeHtml.includes("<code>hours[1]</code>"), "marker inside inline code untouched");
assert(citeHtml.includes("arr[2] = 5") && !/(<pre[\s\S]*?<\/pre>)/.exec(citeHtml)[1].includes("cite-ref"), "marker inside fenced code block untouched");

// unsafe source: valid number renders as plain superscript, never a link
const idsC2 = freshIds();
const docC2 = mkDoc(idsC2);
const fetchC2 = async () => ({ ok: true, json: async () => ({ answer: "Bad source fact [1].", sources: ["javascript:alert(1)"], confidence: 0.5 }) });
new Function("document", "fetch", script)(docC2, fetchC2);
idsC2.input.value = "unsafe cite";
idsC2.composer.listeners.submit({ preventDefault() {} });
await sleep(200);
const citeMsg2 = idsC2.messages.children.find(c => c.className === "message assistant");
assert(citeMsg2.innerHTML.includes('<sup class="cite-ref">1</sup>'), "unsafe source marker renders as plain superscript");
assert(!citeMsg2.innerHTML.includes('href="javascript:'), "unsafe source never becomes a marker link");

// answers without markers render exactly as before
const idsC3 = freshIds();
const docC3 = mkDoc(idsC3);
const fetchC3 = async () => ({ ok: true, json: async () => ({ answer: "No markers here.", sources: citeSources, confidence: 0.5 }) });
new Function("document", "fetch", script)(docC3, fetchC3);
idsC3.input.value = "no markers";
idsC3.composer.listeners.submit({ preventDefault() {} });
await sleep(200);
const citeMsg3 = idsC3.messages.children.find(c => c.className === "message assistant");
assert(citeMsg3.innerHTML.includes("No markers here.") && !citeMsg3.innerHTML.includes("cite-ref"), "no-marker answer is a graceful no-op");
console.log("inline citation tests done");

// --- Test 11: composer auto-grow and send button disabled state ---
const ids13 = freshIds();
const doc13 = { documentElement: new El("html"), getElementById: (id) => (ids13[id] && !ids13[id].removed ? ids13[id] : null), createElement: (t) => new El(t) };
const fetch13 = async () => ({ ok: true, json: async () => ({ answer: "ok", sources: [], confidence: null }) });
new Function("document", "fetch", script)(doc13, fetch13);
assert(ids13.send.disabled === true, "send button disabled while input is empty");
ids13.input.value = "short";
ids13.input.scrollHeight = 90;
ids13.input.listeners.input();
assert(ids13.send.disabled === false, "send button enables once input has text");
assert(ids13.input.style.height === "90px", "textarea grows to fit its content");
ids13.input.scrollHeight = 400;
ids13.input.listeners.input();
assert(ids13.input.style.height === "140px", "textarea height capped at 140px");
ids13.composer.listeners.submit({ preventDefault() {} });
assert(ids13.input.style.height === "", "textarea height reset after send");
await sleep(200);
assert(ids13.send.disabled === true, "send button disabled again once input clears");
console.log("composer tests done");

// --- Test 12: regenerate runs outside the conversation ---
const ids14 = freshIds();
const doc14 = { documentElement: new El("html"), getElementById: (id) => (ids14[id] && !ids14[id].removed ? ids14[id] : null), createElement: (t) => new El(t) };
const calls14 = [];
const fetch14 = async (url, opts) => {
  calls14.push({ url, body: JSON.parse(opts.body) });
  const n = calls14.length;
  return { ok: true, json: async () => ({ answer: "answer " + n, sources: [], confidence: 0.7, conversation_id: "conv-" + n, answer_id: "ans-" + n }) };
};
new Function("document", "fetch", script)(doc14, fetch14);
ids14.input.value = "first question";
ids14.composer.listeners.submit({ preventDefault() {} });
await sleep(150);
const firstA = ids14.messages.children.find(c => c.className === "message assistant");
const row14 = firstA.children.find(c => c.className === "actions");
row14.children.filter(c => c.tagName === "BUTTON")[1].listeners.click();
await sleep(150);
assert(calls14.length === 2 && !("conversation_id" in calls14[1].body), "regenerate omits the stored conversation_id");
ids14.input.value = "follow up";
ids14.composer.listeners.submit({ preventDefault() {} });
await sleep(150);
assert(calls14.length === 3 && calls14[2].body.conversation_id === "conv-1", "follow-up keeps the original conversation after regenerate");
console.log("regen conversation tests done");

// --- Test 13: numbered citation chips and the sources panel ---
const ids15 = freshIds();
const doc15 = { documentElement: new El("html"), getElementById: (id) => (ids15[id] && !ids15[id].removed ? ids15[id] : null), createElement: (t) => new El(t) };
const srcResp = {
  answer: "Two source answer.",
  sources: [
    "https://catalog.usm.edu/index.php?catoid=39#gb-page=245",
    "https://www.usm.edu/graduate-school/index.php",
    "javascript:alert(1)",
  ],
  confidence: 0.65,
  conversation_id: "c-s",
  answer_id: "a-s",
};
const fetch15 = async () => ({ ok: true, json: async () => srcResp });
new Function("document", "fetch", script)(doc15, fetch15);
ids15.input.value = "two sources";
ids15.composer.listeners.submit({ preventDefault() {} });
await sleep(200);
const srcMsg = ids15.messages.children.find(c => c.className === "message assistant");
const srcPanel = srcMsg.children.find(c => c.className === "sources");
assert(!!srcPanel, "sources panel rendered for a multi-source answer");
const srcChips = srcPanel.children.find(c => c.className === "cite-chips");
const srcDet = srcPanel.children.find(c => c.className === "sources-details");
const chipCount = srcChips ? srcChips.innerHTML.split('class="cite-chip"').length - 1 : 0;
assert(chipCount === srcResp.sources.length, "one chip per source");
assert(srcChips.innerHTML.includes('href="https://catalog.usm.edu/index.php?catoid=39#gb-page=245"'), "bulletin chip links to the gb-page anchor");
assert(srcChips.innerHTML.includes("1 · Bulletin p. 245"), "bulletin chip shows numbered compact page label");
assert(srcChips.innerHTML.includes('title="USM Graduate Bulletin, page 245"'), "bulletin chip tooltip carries the full label");
assert(srcChips.innerHTML.includes("2 · www.usm.edu") && srcChips.innerHTML.includes('href="https://www.usm.edu/graduate-school/index.php"'), "plain URL chip shows numbered domain and full href");
assert(!srcChips.innerHTML.match(/<a (?![^>]*rel="noopener")/), "every chip opens with rel noopener");
assert(srcDet.tagName === "DETAILS" && srcDet.attrs.open === undefined && !srcDet.open, "sources details collapsed by default");
assert(srcDet.innerHTML.startsWith("<summary>Sources</summary>"), "details opens with a native summary toggle");
assert(srcDet.innerHTML.includes('<ol class="source-list">'), "details lists sources as a numbered list");
assert(srcDet.innerHTML.includes(">USM Graduate Bulletin, page 245</a>"), "full bulletin label listed in details");
assert(srcDet.innerHTML.includes(">www.usm.edu/graduate-school/index.php</a>"), "plain URL label listed in details");
assert(srcDet.innerHTML.includes('aria-label="65 percent"') && srcDet.innerHTML.includes("width:65%"), "confidence bar sits inside details at 65%");
assert(!(srcChips.innerHTML + srcDet.innerHTML).includes('href="javascript:'), "javascript: source never becomes a link anywhere in the panel");
assert(srcChips.innerHTML.includes('<span class="cite-chip">3 · javascript:alert(1)</span>'), "unsafe source still shown as a plain text chip");
assert(srcDet.innerHTML.includes("<li><span>javascript:alert(1)</span></li>"), "unsafe source listed as plain text in details");
const srcActs = srcMsg.children.find(c => c.className === "actions");
assert(srcMsg.children.indexOf(srcActs) > srcMsg.children.indexOf(srcPanel), "action row stays after the sources panel");

// copy skips the panel: simulate browser childNodes with the real panel included
srcPanel.innerText = "1 · Bulletin p. 245 Sources Grounding confidence 65%";
srcActs.innerText = "Copy";
srcMsg.childNodes = [{ nodeType: 1, className: "", innerText: "Two source answer." }, srcPanel, srcActs];
const copied15 = [];
setNavigator({ clipboard: { writeText: async (t) => { copied15.push(t); } } });
srcActs.children.filter(c => c.tagName === "BUTTON")[0].listeners.click();
await sleep(50);
assert(copied15.length === 1 && copied15[0] === "Two source answer.", "copy excludes the sources panel and action row text");
console.log("sources panel tests done");

// --- Test 14: conversation sidebar with local history ---
const ids16 = freshIds();
const doc16 = mkDoc(ids16);
const calls16 = [];
const fetch16 = async (url, opts) => {
  calls16.push({ url, body: JSON.parse(opts.body) });
  const n = calls16.length;
  return { ok: true, json: async () => ({ answer: "answer " + n, sources: ["https://catalog.usm.edu/index.php?catoid=39#gb-page=" + n], confidence: 0.8, conversation_id: "conv-h" + n, answer_id: "ans-h" + n }) };
};
new Function("document", "fetch", script)(doc16, fetch16);
const longQ = "What are the admission requirements for the Computer Science PhD program at Southern Miss?";
ids16.input.value = longQ;
ids16.composer.listeners.submit({ preventDefault() {} });
await sleep(150);
let saved16 = JSON.parse(storage[HKEY]);
assert(saved16.length === 1 && saved16[0].id === "conv-h1", "completed exchange persists under the backend conversation id");
assert(saved16[0].title.length <= 51 && saved16[0].title.endsWith("…"), "stored title truncated to about 50 chars");
assert(saved16[0].messages.length === 2 && saved16[0].messages[1].answerId === "ans-h1", "user and assistant messages saved with answerId");
assert(ids16["conv-list"].children.length === 1 && convBtn(ids16, 0).textContent === saved16[0].title, "conversation appears in the sidebar list");
assert(convBtn(ids16, 0).title === longQ, "list item title attribute carries the full first question");
assert(convBtn(ids16, 0).attrs["aria-current"] === "true", "active conversation marked with aria-current");

// new chat resets state, keeps the old conversation listed
ids16["new-chat"].listeners.click();
assert(ids16.messages.children.length === 1 && ids16.messages.children[0] === ids16["empty-state"], "new chat clears messages back to the empty state");
assert(ids16["conv-list"].children.length === 1 && convBtn(ids16, 0).attrs["aria-current"] === undefined, "new chat keeps the conversation listed but deselected");
ids16.input.value = "second conversation question";
ids16.composer.listeners.submit({ preventDefault() {} });
await sleep(150);
assert(!("conversation_id" in calls16[1].body), "first question after new chat sends no conversation_id");
saved16 = JSON.parse(storage[HKEY]);
assert(saved16.length === 2 && saved16[0].id === "conv-h2", "next exchange creates a second conversation, newest first");
assert(convBtn(ids16, 0).textContent === "second conversation question", "sidebar lists the new conversation first");

// clicking the old conversation re-renders it and restores its id
convBtn(ids16, 1).listeners.click();
const restoredUser = ids16.messages.children.find(c => c.className === "message user");
const restoredA = ids16.messages.children.find(c => c.className === "message assistant");
assert(!!restoredUser && restoredUser.textContent === longQ, "reopened conversation re-renders its user message");
assert(!!restoredA && restoredA.innerHTML.includes("answer 1"), "reopened conversation re-renders its answer");
assert(!!restoredA && restoredA.children.some(c => c.className === "sources"), "restored answer keeps its sources panel");
const restoredActs = restoredA && restoredA.children.find(c => c.className === "actions");
assert(!!restoredActs && restoredActs.children.filter(c => c.tagName === "BUTTON").length === 5, "restored answer with answerId gets the full action row");
assert(convBtn(ids16, 1).attrs["aria-current"] === "true", "clicked conversation becomes the active item");
ids16.input.value = "follow up in old conversation";
ids16.composer.listeners.submit({ preventDefault() {} });
await sleep(150);
assert(calls16[2].body.conversation_id === "conv-h1", "follow-up after switching carries the reopened conversation id");
saved16 = JSON.parse(storage[HKEY]);
assert(saved16[0].id === "conv-h1" && saved16[0].messages.length === 4, "follow-up appends to the reopened conversation and moves it to front");
console.log("sidebar history tests done");

// --- Test 15: restore on load, eviction at the cap, corrupted storage ---
const ids17 = freshIds();
const seedRecs = [];
for (let i = 1; i <= 30; i++) seedRecs.push({ id: "seed-" + i, title: "seed " + i, updatedAt: i, messages: [
  { role: "user", content: "seed question " + i },
  { role: "assistant", content: "seed answer " + i, sources: [], confidence: null, answerId: null, question: "seed question " + i },
] });
storage[HKEY] = JSON.stringify(seedRecs);
const doc17 = mkDoc(ids17);
const fetch17 = async () => ({ ok: true, json: async () => ({ answer: "fresh", sources: [], confidence: 0.5, conversation_id: "conv-new", answer_id: "a-new" }) });
new Function("document", "fetch", script)(doc17, fetch17);
assert(ids17["conv-list"].children.length === 30, "all stored conversations listed newest first");
const loadedA = ids17.messages.children.find(c => c.className === "message assistant");
assert(!!loadedA && loadedA.innerHTML.includes("seed answer 30"), "page load restores the most recent conversation");
assert(convBtn(ids17, 0).attrs["aria-current"] === "true", "restored conversation is the active item on load");
ids17["new-chat"].listeners.click();
ids17.input.value = "question 31";
ids17.composer.listeners.submit({ preventDefault() {} });
await sleep(150);
const saved17 = JSON.parse(storage[HKEY]);
assert(saved17.length === 30, "history capped at 30 conversations");
assert(saved17[0].id === "conv-new" && !saved17.some(r => r.id === "seed-1"), "oldest conversation evicted at the cap");

const ids18 = freshIds();
storage[HKEY] = "{corrupted json!!";
const doc18 = mkDoc(ids18);
const fetch18 = async () => ({ ok: true, json: async () => ({ answer: "ok", sources: [], confidence: null, conversation_id: "conv-c", answer_id: null }) });
let boot18 = true;
try { new Function("document", "fetch", script)(doc18, fetch18); } catch (e) { boot18 = false; }
assert(boot18, "corrupted localStorage does not break page boot");
assert(ids18["conv-list"].children.length === 0 && !ids18["empty-state"].removed, "corrupted history falls back to an empty list and empty state");
ids18.input.value = "recover";
ids18.composer.listeners.submit({ preventDefault() {} });
await sleep(150);
const saved18 = JSON.parse(storage[HKEY]);
assert(saved18.length === 1 && saved18[0].messages[0].content === "recover", "history recovers by overwriting the corrupted value");
console.log("history persistence tests done");

// --- Test 16: mobile sidebar toggle and stream abort on switch ---
const ids19 = freshIds();
const doc19 = mkDoc(ids19);
const fetch19 = async () => ({ ok: true, json: async () => ({ answer: "m", sources: [], confidence: null, conversation_id: "conv-m", answer_id: null }) });
new Function("document", "fetch", script)(doc19, fetch19);
const menu19 = ids19["sidebar-toggle"];
menu19.listeners.click();
assert(ids19.sidebar.dataset.open === "true", "menu button opens the sidebar");
assert(ids19.scrim.hidden === false, "scrim shown while the sidebar is open");
assert(menu19.attrs["aria-expanded"] === "true", "menu button reports expanded");
assert(ids19["new-chat"].focused === true, "focus moves into the sidebar on open");
assert(ids19.main.inert === true, "page behind the open drawer goes inert");
ids19.sidebar.listeners.keydown({ key: "Escape" });
assert(ids19.sidebar.dataset.open === undefined && ids19.scrim.hidden === true, "Escape closes the sidebar and scrim");
assert(ids19.main.inert === false, "inert lifted from the page when the drawer closes");
assert(menu19.focused === true, "focus returns to the menu button on Escape");
ids19.input.value = "mobile q";
ids19.composer.listeners.submit({ preventDefault() {} });
await sleep(150);
menu19.listeners.click();
convBtn(ids19, 0).listeners.click();
assert(ids19.sidebar.dataset.open === undefined, "selecting a conversation closes the sidebar");

const ids20 = freshIds();
const doc20 = mkDoc(ids20);
const fetch20 = async (url, opts) => {
  const encoder = new TextEncoder();
  let sent = false;
  return { ok: true, body: { getReader: () => ({ read: () => {
    if (!sent) { sent = true; return Promise.resolve({ value: encoder.encode("event: token\ndata: {\"text\": \"half an answer\"}\n\n"), done: false }); }
    return new Promise((_, reject) => { opts.signal.addEventListener("abort", () => { const e = new Error("aborted"); e.name = "AbortError"; reject(e); }); });
  } }) } };
};
new Function("document", "fetch", script)(doc20, fetch20);
ids20.input.value = "will be abandoned";
ids20.composer.listeners.submit({ preventDefault() {} });
await sleep(200);
ids20["new-chat"].listeners.click();
await sleep(100);
assert(ids20.messages.children.length === 1 && ids20.messages.children[0] === ids20["empty-state"], "new chat mid-stream clears to the empty state with no leftover draft");
assert(storage[HKEY] === undefined, "abandoned mid-stream draft is not persisted");
assert(isSendState(ids20.send), "composer back to send state after switching away mid-stream");
console.log("sidebar mobile and abort tests done");

// --- Test 17: votes persist and restore with thumbs locked ---
const ids22 = freshIds();
const doc22 = mkDoc(ids22);
let chatN22 = 0;
let feedback22 = 0;
const fetch22 = async (url, opts) => {
  if (url === "/api/feedback") { feedback22 += 1; return { ok: true, json: async () => ({}) }; }
  chatN22 += 1;
  return { ok: true, json: async () => ({ answer: "vote answer " + chatN22, sources: [], confidence: 0.7, conversation_id: "conv-v", answer_id: "ans-v" + chatN22 }) };
};
new Function("document", "fetch", script)(doc22, fetch22);
ids22.input.value = "vote question";
ids22.composer.listeners.submit({ preventDefault() {} });
await sleep(150);
const vMsg = ids22.messages.children.find(c => c.className === "message assistant");
const vBtns = vMsg.children.find(c => c.className === "actions").children.filter(c => c.tagName === "BUTTON");
vBtns[2].listeners.click(); // thumbs up
await sleep(100);
let vSaved = JSON.parse(storage[HKEY]);
assert(vSaved[0].messages[1].voted === "up", "successful vote persists voted on the stored message");
ids22["new-chat"].listeners.click();
convBtn(ids22, 0).listeners.click();
const vMsg2 = ids22.messages.children.find(c => c.className === "message assistant");
const vRow2 = vMsg2.children.find(c => c.className === "actions");
const vBtns2 = vRow2.children.filter(c => c.tagName === "BUTTON");
assert(vBtns2.length === 5, "restored voted answer keeps the full action row");
assert(vBtns2[2].disabled === true && vBtns2[3].disabled === true, "restored voted answer has thumbs disabled");
assert(!vBtns2[2].listeners && !vBtns2[3].listeners, "no vote handlers on a voted answer, no second POST possible");
assert(vRow2.children.find(c => c.tagName === "SPAN").textContent.includes("Thanks"), "restored voted answer shows the thanks note");
assert(feedback22 === 1, "only the original vote posted feedback");
const vCopyRegen = [vBtns2[0], vBtns2[1]];
assert(vCopyRegen[0].attrs["aria-label"] === "Copy answer" && !!vCopyRegen[1].listeners, "copy and regenerate still live on a voted answer");

// report as incorrect also counts as voted
ids22.input.value = "second vote question";
ids22.composer.listeners.submit({ preventDefault() {} });
await sleep(150);
const vAnswers = ids22.messages.children.filter(c => c.className === "message assistant");
const lastBtns = vAnswers[vAnswers.length - 1].children.find(c => c.className === "actions").children.filter(c => c.tagName === "BUTTON");
lastBtns[3].listeners.click(); // thumbs down
await sleep(100);
lastBtns[4].listeners.click(); // report as incorrect
await sleep(100);
vSaved = JSON.parse(storage[HKEY]);
assert(vSaved[0].messages[3].voted === "incorrect", "report as incorrect persists voted incorrect");
ids22["new-chat"].listeners.click();
convBtn(ids22, 0).listeners.click();
const vAnswers2 = ids22.messages.children.filter(c => c.className === "message assistant");
const repBtns = vAnswers2[1].children.find(c => c.className === "actions").children.filter(c => c.tagName === "BUTTON");
assert(repBtns[2].disabled === true && repBtns[3].disabled === true && repBtns[4].hidden === true, "reported answer restores locked with report hidden");
console.log("vote persistence tests done");

// --- Test 18: non-streaming response discarded after switching away ---
const ids23 = freshIds();
const doc23 = mkDoc(ids23);
const calls23 = [];
let jsonDelay23 = 400;
const fetch23 = async (url, opts) => {
  calls23.push(JSON.parse(opts.body));
  const d = jsonDelay23;
  return { ok: true, json: () => new Promise(r => setTimeout(() => r({ answer: "late answer", sources: [], confidence: 0.9, conversation_id: "conv-late", answer_id: "a-late" }), d)) };
};
new Function("document", "fetch", script)(doc23, fetch23);
ids23.input.value = "slow question";
ids23.composer.listeners.submit({ preventDefault() {} });
await sleep(100);
ids23["new-chat"].listeners.click();
await sleep(500);
assert(ids23.messages.children.length === 1 && ids23.messages.children[0] === ids23["empty-state"], "non-streaming response after switch is not appended");
assert(storage[HKEY] === undefined, "non-streaming response after switch is not saved");
assert(isSendState(ids23.send), "composer back to send state after discarded response");
jsonDelay23 = 0;
ids23.input.value = "next question";
ids23.composer.listeners.submit({ preventDefault() {} });
await sleep(100);
assert(!("conversation_id" in calls23[1]), "discarded response did not clobber conversationId");
console.log("non-streaming abort tests done");
// --- Test 20: follow-up suggestion chips ---
const idsF = freshIds();
const docF = mkDoc(idsF);
const callsF = [];
const fetchF = async (url, opts) => {
  callsF.push({ url, body: JSON.parse(opts.body) });
  if (callsF.length === 1) return { ok: true, json: async () => ({ answer: "The PhD requires 60 hours.", sources: ["https://catalog.usm.edu/x"], confidence: 0.8, conversation_id: "conv-f", answer_id: "ans-f1", follow_ups: ["What funding is available?", "Is a thesis required?"] }) };
  return { ok: true, json: async () => ({ answer: "Funding info.", sources: [], confidence: 0.7, conversation_id: "conv-f", answer_id: "ans-f2", follow_ups: [] }) };
};
new Function("document", "fetch", script)(docF, fetchF);
idsF.input.value = "How many hours?";
idsF.composer.listeners.submit({ preventDefault() {} });
await sleep(150);
const fMsg = idsF.messages.children.find(c => c.className === "message assistant");
const fChips = fMsg.children.find(c => c.className === "follow-ups");
assert(!!fChips, "follow-up chips rendered under the answer");
const fBtns = fChips ? fChips.children.filter(c => c.tagName === "BUTTON") : [];
assert(fBtns.length === 2 && fBtns[0].textContent === "What funding is available?", "chips carry the suggested questions as plain text");
const fPanel = fMsg.children.find(c => c.className === "sources");
const fActs = fMsg.children.find(c => c.className === "actions");
assert(fMsg.children.indexOf(fPanel) < fMsg.children.indexOf(fChips) && fMsg.children.indexOf(fChips) < fMsg.children.indexOf(fActs), "chips sit after the sources panel and before the action row");
const fSaved = JSON.parse(storage[HKEY]);
assert(JSON.stringify(fSaved[0].messages[1].followUps) === JSON.stringify(["What funding is available?", "Is a thesis required?"]), "follow-ups persisted on the stored message");
fBtns[0].listeners.click();
await sleep(150);
const fClick = callsF[callsF.length - 1];
assert(callsF.length === 2 && fClick.body.message === "What funding is available?" && fClick.body.conversation_id === "conv-f", "chip click asks the question in the current conversation");
const fAnswers = idsF.messages.children.filter(c => c.className === "message assistant");
assert(fAnswers.length === 2 && !fAnswers[1].children.some(c => c.className === "follow-ups"), "answer with empty follow_ups renders no chips");
idsF["new-chat"].listeners.click();
convBtn(idsF, 0).listeners.click();
const fRestored = idsF.messages.children.filter(c => c.className === "message assistant");
const rChips = fRestored[0].children.find(c => c.className === "follow-ups");
assert(!!rChips && rChips.children.filter(c => c.tagName === "BUTTON").length === 2, "restored conversation keeps its follow-up chips");
assert(!fRestored[1].children.some(c => c.className === "follow-ups"), "restored answer without follow-ups gets none");

// declines and records saved before the feature carry no chips
const idsD = freshIds();
storage[HKEY] = JSON.stringify([{ id: "old-1", title: "old", updatedAt: 1, messages: [
  { role: "user", content: "old q" },
  { role: "assistant", content: "old answer", sources: [], confidence: null, answerId: null, question: "old q" },
] }]);
const docD = mkDoc(idsD);
const declineText = "I don't have enough information to answer that question accurately. Please contact the USM Graduate School directly for assistance:\n- Email: graduatestudies@usm.edu";
const fetchD = async () => ({ ok: true, json: async () => ({ answer: declineText, sources: [], confidence: 0.0, conversation_id: "conv-d", answer_id: "a-d", follow_ups: [] }) });
new Function("document", "fetch", script)(docD, fetchD);
const oldA = idsD.messages.children.find(c => c.className === "message assistant");
assert(!!oldA && !oldA.children.some(c => c.className === "follow-ups"), "restored message without the followUps field renders no chips");
idsD.input.value = "decline q";
idsD.composer.listeners.submit({ preventDefault() {} });
await sleep(150);
const dAnswers = idsD.messages.children.filter(c => c.className === "message assistant");
assert(dAnswers.length === 2 && !dAnswers[1].children.some(c => c.className === "follow-ups"), "decline answer renders no chips");

// error path never renders chips
const idsG = freshIds();
const docG = mkDoc(idsG);
const fetchG = async () => ({ ok: false, status: 500, text: async () => "boom" });
new Function("document", "fetch", script)(docG, fetchG);
idsG.input.value = "err";
idsG.composer.listeners.submit({ preventDefault() {} });
await sleep(150);
const gErr = idsG.messages.children.find(c => c.className === "message error");
assert(!!gErr && !idsG.messages.children.some(c => c.children && c.children.some(k => k.className === "follow-ups")), "error path renders no chips");
console.log("follow-up chip tests done");

// --- Test 19: markdown export of the active conversation ---
const expBtnHtml = (html.match(/<button id="export-btn"[\s\S]*?<\/button>/) || [""])[0];
assert(expBtnHtml.includes('aria-label="Download this conversation"'), "export button has an aria label");
assert(expBtnHtml.includes('title="Download this conversation"'), "export button has a tooltip");
assert(expBtnHtml.includes("<svg") && expBtnHtml.includes("disabled"), "export button uses an inline svg icon and boots disabled");
assert(/<div class="top-actions">[\s\S]*?id="export-btn"[\s\S]*?id="theme-toggle"/.test(html), "export button sits in the header next to the theme toggle");

const ids24 = freshIds();
const doc24 = mkDoc(ids24);
doc24.body = new El("body");
let anchor24 = null;
const baseCreate24 = doc24.createElement;
doc24.createElement = (t) => { const el = baseCreate24(t); if (t === "a") anchor24 = el; return el; };
const calls24 = [];
const fetch24 = async (url, opts) => {
  calls24.push(JSON.parse(opts.body));
  const n = calls24.length;
  await sleep(250);
  return { ok: true, json: async () => (n === 1
    ? { answer: "**CSC 898** is Dissertation.", sources: ["https://catalog.usm.edu/index.php?catoid=39#gb-page=245"], confidence: 0.8, conversation_id: "conv-x", answer_id: "ans-x1" }
    : { answer: "Second answer.", sources: [], confidence: null, conversation_id: "conv-x", answer_id: "ans-x2" }) };
};
new Function("document", "fetch", script)(doc24, fetch24);
const exp24 = ids24["export-btn"];
const savedCreateURL = URL.createObjectURL;
const savedRevokeURL = URL.revokeObjectURL;
assert(exp24.disabled === true, "export disabled when there is no conversation");
ids24.input.value = "What is CSC 898?";
ids24.composer.listeners.submit({ preventDefault() {} });
await sleep(100);
assert(exp24.disabled === true, "export disabled while a response is in flight");
let blobEarly = null;
URL.createObjectURL = (b) => { blobEarly = b; return "blob:early"; };
exp24.listeners.click();
URL.createObjectURL = savedCreateURL;
assert(blobEarly === null, "export click ignored while a response is in flight");
await sleep(350);
assert(exp24.disabled === false, "export enabled after the first completed exchange");
ids24.input.value = "And the second question?";
ids24.composer.listeners.submit({ preventDefault() {} });
await sleep(450);

let blob24 = null;
const revoked24 = [];
URL.createObjectURL = (b) => { blob24 = b; return "blob:harness-export"; };
URL.revokeObjectURL = (u) => { revoked24.push(u); };
exp24.listeners.click();
URL.createObjectURL = savedCreateURL;
await sleep(20); // revokeObjectURL is deferred with setTimeout(0)
URL.revokeObjectURL = savedRevokeURL;
assert(!!blob24 && blob24.type === "text/markdown", "export builds a markdown blob");
assert(!!anchor24 && anchor24.clicked === true && anchor24.href === "blob:harness-export", "export clicks a temporary anchor pointing at the blob URL");
assert(revoked24.length === 1 && revoked24[0] === "blob:harness-export", "object URL revoked after the download");
assert(doc24.body.children.length === 0, "temporary anchor removed from the document");
const today = new Date().toLocaleDateString("en-CA");
assert(anchor24.download === `what-is-csc-898-${today}.md`, "filename is the slugified title plus the date");
const md24 = blob24 ? await blob24.text() : "";
const expected24 = [
  "# What is CSC 898?",
  "",
  `*Exported from Grad Assistant, The University of Southern Mississippi, ${today}*`,
  "",
  "Answers can contain errors. Verify with the source link or the Graduate School.",
  "",
  "## You",
  "",
  "What is CSC 898?",
  "",
  "## Assistant",
  "",
  "**CSC 898** is Dissertation.",
  "",
  "Sources:",
  "",
  "- [USM Graduate Bulletin, page 245](https://catalog.usm.edu/index.php?catoid=39#gb-page=245)",
  "",
  "Grounding confidence: 80%",
  "",
  "## You",
  "",
  "And the second question?",
  "",
  "## Assistant",
  "",
  "Second answer.",
  "",
].join("\n");
assert(md24 === expected24, "exported markdown matches the expected two-exchange document");
assert((md24.match(/Sources:/g) || []).length === 1 && (md24.match(/Grounding confidence:/g) || []).length === 1, "sources and confidence lines skipped when absent");

ids24["new-chat"].listeners.click();
assert(exp24.disabled === true, "export disabled again after starting a new chat");
ids24.input.value = 'Cost & fees: "PhD" (2026)??';
ids24.composer.listeners.submit({ preventDefault() {} });
await sleep(450);
assert(exp24.disabled === false, "export re-enabled after an exchange in the new chat");
let blob25 = null;
URL.createObjectURL = (b) => { blob25 = b; return "blob:harness-export-2"; };
URL.revokeObjectURL = () => {};
exp24.listeners.click();
URL.createObjectURL = savedCreateURL;
await sleep(20);
URL.revokeObjectURL = savedRevokeURL;
assert(anchor24.download === `cost-fees-phd-2026-${today}.md`, "special characters in the title slugified safely");
const md25 = blob25 ? await blob25.text() : "";
assert(md25.startsWith('# Cost & fees: "PhD" (2026)??'), "exported title keeps the original text as the H1");
assert(!md25.includes("CSC 898"), "export covers only the active conversation");
console.log("export tests done");

// --- Test 21: sidebar management: rename, delete, clear history ---
const ids26 = freshIds();
const doc26 = mkDoc(ids26);
const calls26 = [];
const fetch26 = async (url, opts) => {
  calls26.push(JSON.parse(opts.body));
  const n = calls26.length;
  return { ok: true, json: async () => ({ answer: "mng answer " + n, sources: [], confidence: 0.6, conversation_id: "conv-mng" + n, answer_id: "ans-mng" + n }) };
};
new Function("document", "fetch", script)(doc26, fetch26);
const rowBtns26 = (i) => convRow(ids26, i).children.filter(c => c.tagName === "BUTTON");
const renameInput26 = (i) => convRow(ids26, i).children.find(c => c.tagName === "INPUT");
assert(ids26["clear-history"].hidden === true, "clear history control hidden while the list is empty");
ids26.input.value = "first manage question";
ids26.composer.listeners.submit({ preventDefault() {} });
await sleep(150);
ids26["new-chat"].listeners.click();
ids26.input.value = "second manage question";
ids26.composer.listeners.submit({ preventDefault() {} });
await sleep(150);
assert(ids26["clear-history"].hidden === false, "clear history control appears once conversations exist");
assert(rowBtns26(0).length === 3, "each row carries open, rename, and delete buttons");
const [open26, ren26, del26] = rowBtns26(0);
assert(open26.attrs["aria-current"] === "true" && open26.textContent === "second manage question", "row open button is the active item");
assert(ren26.attrs["aria-label"] === "Rename: second manage question", "rename button aria-label names the conversation");
assert(del26.attrs["aria-label"] === "Delete: second manage question", "delete button aria-label names the conversation");
assert(ren26.attrs.tabindex === "-1" && del26.attrs.tabindex === "-1", "action buttons out of the tab order, one tab stop per row");
assert(ren26.innerHTML.includes("<svg") && del26.innerHTML.includes("<svg"), "action buttons use inline svg icons");
convRow(ids26, 0).listeners.keydown({ key: "ArrowRight", preventDefault() {} });
assert(ren26.focused === true, "ArrowRight on the row reaches the rename action");

// rename commit via Enter
ren26.listeners.click();
let rin = renameInput26(0);
assert(!!rin && rin.value === "second manage question", "rename swaps in an input prefilled with the title");
assert(rin.focused === true, "focus lands in the rename input");
assert(rin.attrs.maxlength === "80" && rin.attrs["aria-label"] === "Rename conversation", "rename input capped at 80 chars with an aria-label");
// arrow keys inside the rename input move the caret, never the roving focus
let rovePrevented = false;
open26.focused = false; ren26.focused = false; del26.focused = false;
convRow(ids26, 0).listeners.keydown({ key: "ArrowRight", target: rin, preventDefault() { rovePrevented = true; } });
assert(rovePrevented === false, "arrow keys are not hijacked while renaming");
assert(!open26.focused && !ren26.focused && !del26.focused, "roving focus stays put while the rename input is open");
rin.value = "  Renamed chat  ";
rin.listeners.keydown({ key: "Enter", preventDefault() {} });
let saved26 = JSON.parse(storage[HKEY]);
assert(saved26[0].title === "Renamed chat", "rename commits trimmed and persists");
assert(saved26[0].id === "conv-mng2" && saved26[0].messages.length === 2, "rename never changes ids or messages");
assert(convBtn(ids26, 0).textContent === "Renamed chat", "sidebar shows the new title after rename");
assert(convBtn(ids26, 0).focused === true, "focus returns to the item after rename commit");

// exporting a renamed conversation uses the new title for H1 and filename
doc26.body = new El("body");
let anchor26 = null;
const baseCreate26 = doc26.createElement;
doc26.createElement = (t) => { const el = baseCreate26(t); if (t === "a") anchor26 = el; return el; };
let blob26 = null;
const savedCreate26 = URL.createObjectURL;
const savedRevoke26 = URL.revokeObjectURL;
URL.createObjectURL = (b) => { blob26 = b; return "blob:renamed-export"; };
URL.revokeObjectURL = () => {};
ids26["export-btn"].listeners.click();
URL.createObjectURL = savedCreate26;
await sleep(20);
URL.revokeObjectURL = savedRevoke26;
const mdRenamed = blob26 ? await blob26.text() : "";
assert(mdRenamed.startsWith("# Renamed chat\n"), "export of a renamed conversation uses the new title as H1");
const today26 = new Date().toLocaleDateString("en-CA");
assert(!!anchor26 && anchor26.download === `renamed-chat-${today26}.md`, "export filename uses the renamed slug");

// rename to empty is rejected
rowBtns26(0)[1].listeners.click();
rin = renameInput26(0);
rin.value = "   ";
rin.listeners.keydown({ key: "Enter", preventDefault() {} });
assert(JSON.parse(storage[HKEY])[0].title === "Renamed chat", "renaming to an empty string keeps the old title");

// Escape cancels
rowBtns26(0)[1].listeners.click();
rin = renameInput26(0);
rin.value = "should not stick";
rin.listeners.keydown({ key: "Escape" });
assert(JSON.parse(storage[HKEY])[0].title === "Renamed chat", "Escape cancels the rename");
assert(convBtn(ids26, 0).focused === true, "focus returns to the item after rename cancel");

// blur commits
rowBtns26(0)[1].listeners.click();
rin = renameInput26(0);
rin.value = "Blur name";
rin.listeners.blur();
assert(JSON.parse(storage[HKEY])[0].title === "Blur name", "blur commits the rename");

// long names are capped at 80 chars
rowBtns26(0)[1].listeners.click();
rin = renameInput26(0);
rin.value = "x".repeat(100);
rin.listeners.keydown({ key: "Enter", preventDefault() {} });
assert(JSON.parse(storage[HKEY])[0].title.length === 80, "rename caps the stored title at 80 chars");

// delete an inactive conversation: two-click confirm, current view untouched
const delInactive = rowBtns26(1)[2];
delInactive.listeners.click();
assert(JSON.parse(storage[HKEY]).length === 2, "first delete click does not delete");
assert(delInactive.dataset.confirm === "true" && delInactive.textContent === "Delete?", "delete flips to an inline confirm");
assert(delInactive.attrs["aria-label"] === "Confirm delete: first manage question", "confirm state announces which conversation");
delInactive.listeners.click();
saved26 = JSON.parse(storage[HKEY]);
assert(saved26.length === 1 && saved26[0].id === "conv-mng2", "second click deletes the conversation from storage");
assert(ids26["conv-list"].children.length === 1, "deleted conversation leaves the list");
assert(!ids26.messages.children.some(c => c === ids26["empty-state"]), "deleting an inactive conversation leaves the current view alone");
assert(ids26.messages.children.some(c => c.className === "message assistant" && c.innerHTML.includes("mng answer 2")), "active conversation still on screen after inactive delete");
assert(convBtn(ids26, 0).focused === true, "focus moves to a remaining conversation after inactive delete");
ids26.input.value = "follow up after delete";
ids26.composer.listeners.submit({ preventDefault() {} });
await sleep(150);
assert(calls26[2].conversation_id === "conv-mng2", "follow-up still carries the active conversation id");

// unconfirmed delete reverts after the timeout
const delActive1 = rowBtns26(0)[2];
delActive1.listeners.click();
assert(delActive1.dataset.confirm === "true", "delete waits in confirm state");
await sleep(4200);
assert(delActive1.dataset.confirm === undefined && delActive1.innerHTML.includes("<svg"), "confirm reverts to the trash icon after a few seconds");
assert(JSON.parse(storage[HKEY]).length === 1, "timed-out confirm deletes nothing");

// deleting the active conversation resets to the empty state
delActive1.listeners.click();
delActive1.listeners.click();
assert(JSON.parse(storage[HKEY]).length === 0, "active conversation removed from storage");
assert(ids26.messages.children.length === 1 && ids26.messages.children[0] === ids26["empty-state"], "deleting the active conversation resets to the empty state");
assert(ids26["export-btn"].disabled === true, "export disables after deleting the active conversation");
assert(ids26["clear-history"].hidden === true, "clear history hides again once the list is empty");
ids26.input.value = "after delete question";
ids26.composer.listeners.submit({ preventDefault() {} });
await sleep(150);
assert(!("conversation_id" in calls26[3]), "next question after active delete starts a new conversation");
saved26 = JSON.parse(storage[HKEY]);
assert(saved26.length === 1 && saved26[0].id === "conv-mng4", "new conversation recorded after the delete");

// clear history: inline confirm, wipes the storage key
const clear26 = ids26["clear-history"];
clear26.listeners.click();
assert(clear26.dataset.confirm === "true" && clear26.textContent === "Clear all history?", "clear history asks for an inline confirm");
assert(storage[HKEY] !== undefined, "first clear click wipes nothing");
clear26.listeners.click();
assert(storage[HKEY] === undefined, "confirmed clear removes the storage key");
assert(ids26["conv-list"].children.length === 0, "confirmed clear empties the sidebar list");
assert(ids26.messages.children.length === 1 && ids26.messages.children[0] === ids26["empty-state"], "confirmed clear resets to the empty state");
assert(ids26["export-btn"].disabled === true, "export disables after clearing history");
assert(clear26.hidden === true && clear26.textContent === "Clear history" && clear26.dataset.confirm === undefined, "clear control resets and hides after clearing");

// unconfirmed clear reverts after the timeout
ids26.input.value = "after clear question";
ids26.composer.listeners.submit({ preventDefault() {} });
await sleep(150);
clear26.listeners.click();
await sleep(4200);
assert(clear26.dataset.confirm === undefined && clear26.textContent === "Clear history", "clear confirm reverts after a few seconds");
assert(JSON.parse(storage[HKEY]).length === 1, "timed-out clear confirm wipes nothing");
console.log("sidebar management tests done");

// --- Test 21b: rename and delete during an in-flight stream ---
const ids27 = freshIds();
const doc27 = mkDoc(ids27);
let calls27 = 0;
const fetch27 = async (url, opts) => {
  calls27 += 1;
  if (calls27 === 1) return { ok: true, json: async () => ({ answer: "settled answer", sources: [], confidence: null, conversation_id: "conv-x", answer_id: null }) };
  const encoder = new TextEncoder();
  let sent = false;
  return { ok: true, body: { getReader: () => ({ read: () => {
    if (!sent) { sent = true; return Promise.resolve({ value: encoder.encode("event: token\ndata: {\"text\": \"streaming\"}\n\n"), done: false }); }
    return new Promise((_, reject) => { opts.signal.addEventListener("abort", () => { const e = new Error("aborted"); e.name = "AbortError"; reject(e); }); });
  } }) } };
};
new Function("document", "fetch", script)(doc27, fetch27);
const rowBtns27 = (i) => convRow(ids27, i).children.filter(c => c.tagName === "BUTTON");
ids27.input.value = "stream q one";
ids27.composer.listeners.submit({ preventDefault() {} });
await sleep(150);
ids27.input.value = "stream q two";
ids27.composer.listeners.submit({ preventDefault() {} });
await sleep(200);
const delMid = rowBtns27(0)[2];
delMid.listeners.click();
delMid.listeners.click();
assert(delMid.dataset.confirm === undefined, "delete on the active conversation is inert mid-stream");
assert(JSON.parse(storage[HKEY]).length === 1 && JSON.parse(storage[HKEY])[0].id === "conv-x", "active conversation survives delete clicks mid-stream");
rowBtns27(0)[1].listeners.click();
const rin27 = convRow(ids27, 0).children.find(c => c.tagName === "INPUT");
rin27.value = "renamed mid stream";
rin27.listeners.keydown({ key: "Enter", preventDefault() {} });
assert(JSON.parse(storage[HKEY])[0].title === "renamed mid stream", "rename works safely mid-stream");
ids27.send.listeners.click({ preventDefault() {} });
await sleep(200);
const saved27 = JSON.parse(storage[HKEY]);
assert(saved27[0].id === "conv-x" && saved27[0].messages.length === 4, "stopped stream still saves into the renamed conversation");
assert(saved27[0].title === "renamed mid stream", "mid-stream rename survives the exchange save");
const delAfter = rowBtns27(0)[2];
delAfter.listeners.click();
delAfter.listeners.click();
assert(storage[HKEY] === "[]" || JSON.parse(storage[HKEY]).length === 0, "delete works again once the stream has ended");
assert(ids27.messages.children.length === 1 && ids27.messages.children[0] === ids27["empty-state"], "post-stream active delete resets to the empty state");
console.log("mid-stream management tests done");
