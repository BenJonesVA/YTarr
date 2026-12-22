// On youtube.com: the YTarr button by a video's Like and Share buttons, and a short message after
// "Send to YTarr" in the right-click menu. The background script does all the talking to YTarr.

const ext = globalThis.browser ?? globalThis.chrome;

const LABELS = {
  none: "YTarr",
  adding: "Adding…",
  queued: "Queued",
  downloading: "Downloading",
  downloaded: "Downloaded",
  requested: "Requested",
  declined: "Declined",
  asked: "Asked before",
  failed: "Try again",
  error: "YTarr: retry",
};
const TITLES = {
  download: "Download this video with YTarr",
  request: "Ask for this video in YTarr",
};
const SENT = {
  adding: "Sending to YTarr…",
  queued: "Added to YTarr's download queue",
  downloading: "YTarr is downloading this now",
  downloaded: "Already in your YTarr library",
  requested: "Requested. An admin needs to approve it",
  declined: "An admin declined this request",
  asked: "You already asked for this",
};
const BAD = new Set(["failed", "error", "declined", "asked"]);
const POLL_MS = 2000;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function ask(type, url) {
  const r = await ext.runtime.sendMessage({ type, url });
  if (!r?.ok) throw new Error(r?.error ?? "The extension didn't answer");
  return r.result;
}

function element(tag, props = {}) {
  return Object.assign(document.createElement(tag), props);
}

// In a closed shadow root: YouTube's styles don't leak in, and its scripts can't reach inside.
function shadowed(css, ...children) {
  const host = element("div");
  const root = host.attachShadow({ mode: "closed" });
  root.append(element("style", { textContent: css }), ...children);
  return host;
}

// ---- the button ----

const button = element("button", { type: "button" });
const buttonHost = shadowed(
  // !important: otherwise the page's own rules for the element win over :host.
  `:host { display: inline-flex !important; flex: none !important; margin: 0 8px 0 0 !important; }
   :host([data-shorts]) {
     width: 48px !important; margin: 0 0 12px !important; justify-content: center !important;
   }
   button {
     height: 40px; padding: 0 16px; border: 0; border-radius: 20px; cursor: pointer;
     font: 500 14px/40px Roboto, Arial, sans-serif; white-space: nowrap;
     color: var(--yt-spec-text-primary, #0f0f0f);
     background: var(--yt-spec-badge-chip-background, rgba(0, 0, 0, 0.05));
   }
   :host([data-shorts]) button { flex: none; padding: 0 4px; min-width: 48px; font-size: 10px; }
   button:hover:enabled { filter: brightness(0.9); }
   button:disabled { cursor: default; opacity: 0.7; }
   button[data-state="none"] { background: #e03131; color: #fff; }`,
  button,
);
buttonHost.id = "ytarr-button";

let shownPath = null; // the video the button is about, as videoPath() gives it
let shown = null; // what YTarr said about it; null hides the button
let turn = 0; // answers to an older question are dropped

// Identifies the open video, ignoring the parts of the address that change while watching.
function videoPath() {
  if (location.pathname === "/watch") {
    const id = new URLSearchParams(location.search).get("v");
    return id && `/watch?v=${id}`;
  }
  return /^\/(shorts|live)\/[\w-]{11}/.exec(location.pathname)?.[0] ?? null;
}

function show(v) {
  shown = v;
  if (v) {
    button.textContent = LABELS[v.state] ?? v.state;
    button.dataset.state = v.state;
    button.disabled = !v.can_send;
    button.title = v.message ?? (v.state === "none" ? TITLES[v.action] : "");
  }
  place();
}

async function refresh(type = "video") {
  const mine = ++turn;
  const url = location.origin + shownPath;
  try {
    let v = await ask(type, url);
    while (mine === turn) {
      show(v);
      if (v?.state !== "adding") return;
      await sleep(POLL_MS);
      if (mine === turn) v = await ask("video", url);
    }
  } catch (e) {
    // The extension was updated or removed: this copy of the script can't reach it any more.
    if (mine === turn) show(null);
    console.debug("YTarr:", e);
  }
}

button.addEventListener("click", (ev) => {
  ev.stopPropagation();
  if (!ev.isTrusted) return;
  button.disabled = true;
  void refresh("send-video");
});

// Shorts keeps the next and previous videos on the page too, above and below the window.
const onScreen = (el) => {
  const r = el.getBoundingClientRect();
  const middle = (r.top + r.bottom) / 2;
  return r.width > 0 && middle > 0 && middle < innerHeight;
};

// Where the button goes, or null while YouTube is still drawing the page.
function spot() {
  if (shownPath?.startsWith("/shorts/")) {
    const bars = document.querySelectorAll(
      "reel-action-bar-view-model, ytd-reel-video-renderer #actions",
    );
    return [...bars].find(onScreen) ?? null;
  }
  return (
    document.querySelector("ytd-watch-metadata #actions-inner ytd-menu-renderer") ??
    document.querySelector("ytd-watch-metadata #actions-inner") ??
    document.querySelector("ytd-watch-metadata #actions")
  );
}

function place() {
  const parent = shown && shownPath ? spot() : null;
  if (!parent) {
    buttonHost.remove();
    return;
  }
  buttonHost.toggleAttribute("data-shorts", shownPath.startsWith("/shorts/"));
  if (buttonHost.parentElement !== parent) parent.prepend(buttonHost);
}

// YouTube changes videos without loading a page and redraws the button row when it likes, so
// look again every second as well as when it says it has navigated.
function check() {
  const path = videoPath();
  if (path !== shownPath) {
    shownPath = path;
    turn++;
    show(null);
    if (path) void refresh();
  } else {
    place();
  }
}

document.addEventListener("yt-navigate-finish", check);
document.addEventListener("visibilitychange", () => {
  // Back on the tab: the download may have moved on, or a browser been connected.
  if (!document.hidden && shownPath && shown?.state !== "adding") void refresh();
});
setInterval(() => {
  if (!document.hidden) check();
}, 1000);
check();

// ---- the message after a right-click send ----

const toast = element("div", { role: "status" });
const toastHost = shadowed(
  `div {
     position: fixed; left: 24px; bottom: 24px; z-index: 2147483647; max-width: 360px;
     padding: 12px 16px; border-radius: 8px; background: #212529; color: #fff;
     font: 14px/1.4 Roboto, Arial, sans-serif; box-shadow: 0 4px 16px rgba(0, 0, 0, 0.4);
   }
   div[data-bad] { background: #a13d06; }`,
  toast,
);
let toastTimer;

function notify(v) {
  const bad = BAD.has(v.state);
  toast.textContent = (bad && v.message) || SENT[v.state] || v.message || "Sent to YTarr";
  toast.toggleAttribute("data-bad", bad);
  if (!toastHost.isConnected) document.body.append(toastHost);
  clearTimeout(toastTimer);
  if (v.state !== "adding") toastTimer = setTimeout(() => toastHost.remove(), bad ? 8000 : 4000);
}

let toastTurn = 0;

async function followSent(link, v) {
  const mine = ++toastTurn;
  notify(v);
  while (v?.state === "adding") {
    await sleep(POLL_MS);
    if (mine !== toastTurn) return; // a newer send has the message now
    v = await ask("video", link);
    if (v && mine === toastTurn) notify(v);
  }
  if (shownPath && v?.id && shownPath.includes(v.id)) void refresh();
}

ext.runtime.onMessage.addListener((msg) => {
  if (msg?.type !== "sent") return;
  followSent(msg.link, msg.result).catch((e) => {
    toastHost.remove();
    console.debug("YTarr:", e);
  });
});
