// YTarr extension: sends videos picked on YouTube to the person's own YTarr server, to download,
// and asks YTarr whether it has the video they have open. If they share their YouTube sign-in, it
// also sends this browser's youtube.com cookies, so YTarr can read their Home feed, subscriptions,
// likes and history for recommendations. It reads nothing else, and sends only to that server.
//
// Sharing is the "cookies" permission itself: optional in the Chrome Web Store version, granted
// from the start in copies downloaded from YTarr, whose Profile page says what they do.

const ext = globalThis.browser ?? globalThis.chrome;
const SYNC = "ytarr-sync"; // every few hours: keeps YTarr's copy fresh as YouTube rotates them
const SOON = "ytarr-soon"; // shortly after signing in or out of YouTube
const RETRY = "ytarr-retry"; // after a send that didn't get through
const PERIOD_MINUTES = 6 * 60;
// A send is often due the moment the browser starts, before the network is up. So the first
// failures are retried without a word, and only then reported (and retried less often).
const RETRY_MINUTES = [1, 2, 5, 15, 30];
const QUIET_TRIES = 2;
const SIGN_IN_COOKIES = new Set(["SID", "__Secure-1PSID", "__Secure-3PSID", "SAPISID"]);

function browserName() {
  const ua = navigator.userAgent;
  if (ua.includes("Firefox/")) return "Firefox";
  if (ua.includes("Edg/")) return "Edge";
  if (ua.includes("OPR/")) return "Opera";
  return "Chrome";
}

async function settings() {
  return ext.storage.local.get(["server", "token", "last"]);
}

async function call(server, token, path, init = {}) {
  let res;
  try {
    res = await fetch(server + path, {
      ...init,
      credentials: "omit",
      headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    });
  } catch {
    throw new Error(`Can't reach YTarr at ${server}`);
  }
  let body = null;
  try {
    body = await res.json();
  } catch {
    // not JSON: fall through to the status
  }
  if (!res.ok) {
    const detail = typeof body?.detail === "string" ? body.detail : null;
    const err = new Error(detail ?? `YTarr answered ${res.status}`);
    err.status = res.status;
    throw err;
  }
  return body;
}

const sharesCookies = () => ext.permissions.contains({ permissions: ["cookies"] });

async function youtubeCookies() {
  // A browser may only add the API when this script next starts; the retry then finds it.
  if (!ext.cookies) throw new Error("Cookie access isn't ready yet");
  const all = await ext.cookies.getAll({ domain: "youtube.com" });
  return all.map((c) => ({
    domain: c.domain,
    name: c.name,
    value: c.value,
    path: c.path,
    secure: c.secure,
    httpOnly: c.httpOnly,
    hostOnly: c.hostOnly,
    expirationDate: c.expirationDate,
  }));
}

// Whether YTarr hands out a newer version than this one. Copies loaded by hand never update
// themselves, so the badge and the popup say so.
function outdated(offered) {
  if (ext.runtime.getManifest().update_url) return false; // from a store, which updates it
  const parts = (v) => v.split(".").map(Number);
  const [theirs, ours] = [parts(offered ?? "0"), parts(ext.runtime.getManifest().version)];
  for (let i = 0; i < 4; i++) {
    const diff = (theirs[i] ?? 0) - (ours[i] ?? 0);
    if (diff) return diff > 0;
  }
  return false;
}

async function setBadge(last) {
  const failed = last && !last.ok;
  const update = last?.ok && last.update;
  await ext.action.setBadgeText({ text: failed ? "!" : update ? "↑" : "" });
  await ext.action.setBadgeBackgroundColor({ color: failed ? "#e8590c" : "#1971c2" });
}

// No answer at all, or a proxy answering for a server that is down or restarting.
function unreachable(e) {
  return !e.status || [502, 503, 504].includes(e.status);
}

// `background`: nobody is waiting for the result, so a passing failure can stay quiet.
async function sync({ background = false } = {}) {
  const { server, token } = await settings();
  if (!server || !token) return { ok: false, error: "Not connected to YTarr" };
  const { tries = 0 } = await ext.storage.local.get("tries");
  let last;
  let failures = 0;
  let update = false;
  try {
    // Asked first: the version matters even when there are no cookies to send.
    let status = await call(server, token, `/api/extension/status?browser=${browserName()}`);
    update = outdated(status.extension_version);
    const cookies = await sharesCookies();
    if (cookies) {
      status = await call(server, token, "/api/extension/cookies", {
        method: "POST",
        body: JSON.stringify({ cookies: await youtubeCookies(), browser: browserName() }),
      });
    }
    last = { ok: true, at: Date.now(), status, update, cookies };
  } catch (e) {
    last = { ok: false, at: Date.now(), error: e.message, unpaired: e.status === 401, update };
    if (unreachable(e)) {
      failures = tries + 1;
      last.retrying = true;
      const wait = RETRY_MINUTES[Math.min(failures, RETRY_MINUTES.length) - 1];
      await ext.alarms.create(RETRY, { delayInMinutes: wait });
    }
  }
  await ext.storage.local.set({ tries: failures });
  if (!failures) await ext.alarms.clear(RETRY);
  if (background && failures && failures <= QUIET_TRIES) return last;
  await ext.storage.local.set({ last });
  await setBadge(last);
  return last;
}

async function ensureAlarm() {
  const { server } = await settings();
  if (!server) return;
  if (!(await ext.alarms.get(SYNC))) {
    await ext.alarms.create(SYNC, { delayInMinutes: 1, periodInMinutes: PERIOD_MINUTES });
  }
}

async function pair(server, token) {
  const status = await call(server, token, `/api/extension/status?browser=${browserName()}`);
  await ext.storage.local.set({ server, token, last: null });
  await ext.alarms.clear(SYNC);
  await ensureAlarm();
  return { status, last: await sync() };
}

// A copy downloaded from the Profile page has its connection inside. Use it once: after that the
// person may have connected with a code instead, or disconnected.
async function connectFromDownload() {
  let found;
  try {
    found = await (await fetch(ext.runtime.getURL("connection.json"))).json();
  } catch {
    return; // a copy without one
  }
  const { baked } = await ext.storage.local.get("baked");
  if (baked === found.token) return;
  try {
    await pair(found.server, found.token);
    await ext.storage.local.remove("connectError");
  } catch (e) {
    await ext.storage.local.set({ connectError: e.message });
    // Refused for good (an old download); anything else is tried again next time.
    if (e.status !== 401) return;
  }
  await ext.storage.local.set({ baked: found.token });
}

async function forget() {
  const { baked } = await ext.storage.local.get("baked");
  const { server, token } = await settings();
  if (server && token) {
    await call(server, token, "/api/extension", { method: "DELETE" }).catch(() => {});
  }
  await ext.alarms.clearAll();
  await ext.storage.local.clear();
  if (baked) await ext.storage.local.set({ baked });
  await setBadge(null);
}

// ---- videos ----

const VIDEO_ID = /^[A-Za-z0-9_-]{11}$/;

// The video a YouTube link points at, as {id, url} with nothing else from the link, or null.
function videoRef(link) {
  let u;
  try {
    u = new URL(link);
  } catch {
    return null;
  }
  const host = u.hostname.replace(/^(www|m|music)\./, "");
  const [head, next] = u.pathname.split("/").filter(Boolean);
  let id = null;
  if (host === "youtu.be") id = head;
  else if (host !== "youtube.com") return null;
  else if (head === "watch") id = u.searchParams.get("v");
  else if (["shorts", "live", "embed"].includes(head)) id = next;
  if (!VIDEO_ID.test(id ?? "")) return null;
  // YTarr files Shorts separately, and only the link says that it is one.
  const path = head === "shorts" && host === "youtube.com" ? `shorts/${id}` : `watch?v=${id}`;
  return { id, url: `https://www.youtube.com/${path}` };
}

// What YTarr knows about the video at `link`; null if it isn't a video or nothing is paired.
async function video(link, send = false) {
  const ref = videoRef(link);
  const { server, token } = await settings();
  if (!ref || !server || !token) return null;
  try {
    if (!send) return await call(server, token, `/api/extension/videos/${ref.id}`);
    return await call(server, token, "/api/extension/videos", {
      method: "POST",
      body: JSON.stringify({ url: ref.url }),
    });
  } catch (e) {
    // A YTarr from before this feature answers 404 here, or 405 to a send.
    const old = e.status === 404 || e.status === 405;
    const message = old ? "Update your YTarr server to send it videos from here." : e.message;
    return { id: ref.id, state: "error", can_send: true, message };
  }
}

const MENU_LINK = "ytarr-link";
const MENU_PAGE = "ytarr-page";

async function createMenus() {
  await ext.contextMenus.removeAll();
  const on = (paths) => paths.map((p) => `*://*.youtube.com/${p}`);
  ext.contextMenus.create({
    id: MENU_LINK,
    title: "Send to YTarr",
    contexts: ["link"],
    documentUrlPatterns: on(["*"]),
    targetUrlPatterns: [...on(["watch*", "shorts/*", "live/*"]), "*://youtu.be/*"],
  });
  ext.contextMenus.create({
    id: MENU_PAGE,
    title: "Send this video to YTarr",
    contexts: ["page", "video"],
    documentUrlPatterns: on(["watch*", "shorts/*", "live/*"]),
  });
}

ext.contextMenus.onClicked.addListener(async (info, tab) => {
  const link = info.menuItemId === MENU_LINK ? info.linkUrl : (tab?.url ?? info.pageUrl);
  try {
    const { server } = await settings();
    if (!server) {
      await ext.runtime.openOptionsPage();
      return;
    }
    const result = (await video(link, true)) ?? {
      state: "error",
      message: "That link isn't a video.",
    };
    if (tab?.id === undefined) return;
    try {
      await ext.tabs.sendMessage(tab.id, { type: "sent", link, result });
    } catch {
      // No page script there (the tab is older than the extension, or it's the mobile site).
      const ok = result.state !== "error" && result.state !== "failed";
      await ext.action.setBadgeBackgroundColor({ color: ok ? "#2b8a3e" : "#e8590c", tabId: tab.id });
      await ext.action.setBadgeText({ text: ok ? "✓" : "!", tabId: tab.id });
      setTimeout(() => {
        // null, not "": back to the badge every tab shares. The tab may be gone by now.
        ext.action.setBadgeText({ text: null, tabId: tab.id }).catch(() => {});
      }, 5000);
    }
  } catch (e) {
    console.warn("YTarr: sending a video failed", e);
  }
});

// Page scripts run inside youtube.com, so keep the token out of their reach (Chrome only).
ext.storage.local.setAccessLevel?.({ accessLevel: "TRUSTED_CONTEXTS" })?.catch(() => {});

// On every start of this script, not only on install: YTarr may have been out of reach then.
connectFromDownload().catch((e) => console.warn("YTarr: couldn't connect", e));

ext.runtime.onInstalled.addListener(createMenus);
ext.runtime.onInstalled.addListener(ensureAlarm);
ext.runtime.onStartup.addListener(ensureAlarm);

ext.alarms.onAlarm.addListener(async (alarm) => {
  if (![SYNC, SOON, RETRY].includes(alarm.name)) return;
  try {
    await sync({ background: true });
  } catch (e) {
    console.warn("YTarr: sending cookies failed", e);
  }
});

async function onCookieChanged({ cookie, cause }) {
  // Signing in or out of YouTube: tell YTarr soon (an alarm survives the worker stopping).
  if (cause === "overwrite" || !SIGN_IN_COOKIES.has(cookie.name)) return;
  if (!cookie.domain.endsWith("youtube.com")) return;
  try {
    const { server } = await settings();
    if (server) await ext.alarms.create(SOON, { delayInMinutes: 1 });
  } catch (e) {
    console.warn("YTarr: couldn't schedule a send", e);
  }
}

// The API is missing until sharing is turned on, which can happen while this script runs.
function watchCookies() {
  const changed = ext.cookies?.onChanged;
  if (changed && !changed.hasListener(onCookieChanged)) changed.addListener(onCookieChanged);
}
watchCookies();
ext.permissions.onAdded.addListener(watchCookies);

ext.runtime.onMessage.addListener((msg, sender, reply) => {
  const forPages = {
    video: () => video(msg.url),
    "send-video": () => video(msg.url, true),
  };
  // Only the extension's own pages may pair, sync or disconnect; page scripts can't.
  const own = sender.url?.startsWith(ext.runtime.getURL(""));
  const forOwn = {
    pair: () => pair(msg.server, msg.token),
    sync: () => sync(),
    forget: () => forget(),
  };
  const run = { ...forPages, ...(own ? forOwn : {}) }[msg?.type];
  if (!run) return false;
  run().then(
    (result) => reply({ ok: true, result }),
    (e) => reply({ ok: false, error: e.message }),
  );
  return true; // reply comes later
});
