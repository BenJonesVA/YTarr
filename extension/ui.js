// The popup and the setup tab. Mostly the same markup, and body[data-mode] picks what shows;
// only the setup tab has the cookie sharing choice.

const ext = globalThis.browser ?? globalThis.chrome;
const mode = document.body.dataset.mode;
const $ = (id) => document.getElementById(id);

function ago(ts) {
  const s = Math.round((Date.now() - ts) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return new Date(ts).toLocaleString();
}

async function ask(type, extra = {}) {
  const r = await ext.runtime.sendMessage({ type, ...extra });
  if (!r?.ok) throw new Error(r?.error ?? "The extension didn't answer");
  return r.result;
}

// "ytarr:" + base64url(JSON {s: server address, t: token}), made on the YTarr Profile page.
function parseCode(raw) {
  const m = raw.trim().match(/^ytarr:([A-Za-z0-9_-]+=*)$/);
  if (!m) throw new Error("That isn't a YTarr connection code. Copy it again from your Profile.");
  let data;
  try {
    data = JSON.parse(atob(m[1].replaceAll("-", "+").replaceAll("_", "/")));
  } catch {
    throw new Error("That connection code is incomplete. Copy it again.");
  }
  const url = new URL(data.s);
  if (!/^https?:$/.test(url.protocol) || typeof data.t !== "string") {
    throw new Error("That connection code is damaged. Make a new one.");
  }
  return { server: url.origin, token: data.t, pattern: `${url.protocol}//${url.hostname}/*` };
}

function showStatus(last, user) {
  const el = $("status");
  el.className = "";
  if (!last) {
    el.textContent = "Sending…";
    return;
  }
  if (last.ok && last.cookies === false) {
    el.className = "ok";
    el.textContent = "Ready to send videos. Cookie sharing is off.";
  } else if (last.ok) {
    el.className = "ok";
    el.textContent = `Cookies sent ${ago(last.at)}.`;
    if (last.status?.feed_error) {
      el.className = "error";
      el.textContent += ` YTarr says: ${last.status.feed_error}`;
    }
  } else {
    el.className = "error";
    el.textContent = last.unpaired
      ? "YTarr disconnected this browser. Make a new code in YTarr and connect again."
      : `Last try ${ago(last.at)}: ${last.error}${last.retrying ? ". Trying again soon." : ""}`;
  }
  if (user) $("user").textContent = ` as ${user}`;
}

const COOKIES = { permissions: ["cookies"] };

async function render() {
  const { server, last, connectError } = await ext.storage.local.get([
    "server",
    "last",
    "connectError",
  ]);
  $("update").hidden = !(server && last?.update);
  if (server) $("update-link").href = `${server}/profile#extension`;
  $("connect-error").hidden = !connectError;
  $("connect-error").textContent = connectError ?? "";
  const unpaired = !server || last?.unpaired;
  $("connected").hidden = !server;
  $("disconnected").hidden = !!server;
  $("pair").hidden = !unpaired;
  if (server) {
    $("server").textContent = server;
    const sharing = await ext.permissions.contains(COOKIES);
    $("sync").hidden = !sharing;
    if (mode === "setup") {
      $("share-server").textContent = server;
      $("share").hidden = sharing;
      // Copies downloaded from YTarr always share, so there is nothing to turn off but themselves.
      const optional = ext.runtime.getManifest().optional_permissions?.includes("cookies");
      $("unshare").hidden = !(sharing && optional);
    }
    showStatus(last, last?.status?.user);
  }
}

// ---- the video in the current tab (popup only) ----

const LABELS = {
  none: { download: "Download this video", request: "Request this video" },
  adding: "Adding…",
  queued: "In the queue",
  downloading: "Downloading",
  downloaded: "In your library",
  requested: "Requested",
  declined: "Request declined",
  asked: "Already asked for",
  failed: "Try again",
  error: "Try again",
};
let videoUrl = null;

function showVideo(v) {
  $("video").hidden = !v;
  if (!v) return;
  const label = LABELS[v.state] ?? v.state;
  $("video-send").textContent = typeof label === "string" ? label : label[v.action];
  $("video-send").disabled = !v.can_send;
  $("video-message").textContent = v.message ?? "";
  $("video-message").hidden = !v.message;
  $("video-message").className = ["failed", "error"].includes(v.state) ? "error" : "muted";
}

async function followVideo(type) {
  let v = await ask(type, { url: videoUrl });
  showVideo(v);
  while (v?.state === "adding") {
    await new Promise((r) => setTimeout(r, 2000));
    v = await ask("video", { url: videoUrl });
    showVideo(v);
  }
}

async function startVideo() {
  // The address is only visible for YouTube tabs: the extension has no access to others.
  const [tab] = await ext.tabs.query({ active: true, currentWindow: true });
  if (!tab?.url) return;
  videoUrl = tab.url;
  $("video-title").textContent = (tab.title ?? "").replace(/^\(\d+\) /, "").replace(/ - YouTube$/, "");
  await followVideo("video");
}

$("video-send").addEventListener("click", () => {
  $("video-send").disabled = true;
  followVideo("send-video").catch((e) =>
    showVideo({ state: "error", can_send: true, message: e.message }),
  );
});

$("sync").addEventListener("click", async () => {
  const btn = $("sync");
  btn.disabled = true;
  $("status").className = "";
  $("status").textContent = "Sending…";
  try {
    await ask("sync");
  } catch (e) {
    $("status").textContent = e.message;
  }
  btn.disabled = false;
  await render();
});

// The browser asks too, and only from a click.
$("share-on")?.addEventListener("click", async () => {
  const err = $("share-error");
  err.hidden = true;
  try {
    if (await ext.permissions.request(COOKIES)) await ask("sync");
  } catch (e) {
    err.textContent = e.message;
    err.hidden = false;
  }
  await render();
});

$("unshare")?.addEventListener("click", async () => {
  try {
    await ext.permissions.remove(COOKIES);
    await ask("sync");
  } catch (e) {
    $("status").textContent = e.message;
  }
  await render();
});

async function openSetup() {
  try {
    await ext.runtime.openOptionsPage();
  } finally {
    window.close();
  }
}
$("settings").addEventListener("click", openSetup);
$("open-setup").addEventListener("click", openSetup);

$("forget").addEventListener("click", async () => {
  try {
    await ask("forget");
  } catch (e) {
    $("status").textContent = e.message;
  }
  await render();
});

$("pair-form").addEventListener("submit", (ev) => {
  ev.preventDefault();
  const err = $("pair-error");
  err.hidden = true;
  let code;
  try {
    code = parseCode($("code").value);
  } catch (e) {
    err.textContent = e.message;
    err.hidden = false;
    return;
  }
  // Ask for access to the YTarr server (and YouTube, if not yet granted) straight from the
  // click: browsers only allow the prompt from a user action.
  ext.permissions
    .request({ origins: [code.pattern, "*://*.youtube.com/*"] })
    .then(async (granted) => {
      if (!granted) throw new Error("The extension needs permission to talk to your YTarr server.");
      const btn = ev.submitter;
      if (btn) btn.disabled = true;
      try {
        await ask("pair", { server: code.server, token: code.token });
        $("code").value = "";
      } finally {
        if (btn) btn.disabled = false;
      }
    })
    .catch((e) => {
      err.textContent = e.message;
      err.hidden = false;
    })
    .then(render)
    .catch((e) => console.warn("YTarr: couldn't redraw", e));
});

ext.storage.onChanged.addListener(render);
await render();
if (mode === "setup") $("code").focus();
else await startVideo().catch((e) => console.warn("YTarr: couldn't check this video", e));
