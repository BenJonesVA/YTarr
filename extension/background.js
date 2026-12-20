// YTarr extension: sends this browser's youtube.com cookies to the person's own YTarr server,
// so YTarr can read their YouTube Home feed, subscriptions and history for recommendations.
// It reads nothing else, and sends only to the server it was paired with.

const ext = globalThis.browser ?? globalThis.chrome;
const SYNC = "ytarr-sync"; // every few hours: keeps YTarr's copy fresh as YouTube rotates them
const SOON = "ytarr-soon"; // shortly after signing in or out of YouTube
const PERIOD_MINUTES = 6 * 60;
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

async function youtubeCookies() {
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

async function setBadge(ok) {
  await ext.action.setBadgeText({ text: ok ? "" : "!" });
  if (!ok) await ext.action.setBadgeBackgroundColor({ color: "#e8590c" });
}

async function sync() {
  const { server, token } = await settings();
  if (!server || !token) return { ok: false, error: "Not connected to YTarr" };
  let last;
  try {
    const status = await call(server, token, "/api/extension/cookies", {
      method: "POST",
      body: JSON.stringify({ cookies: await youtubeCookies(), browser: browserName() }),
    });
    last = { ok: true, at: Date.now(), status };
  } catch (e) {
    last = { ok: false, at: Date.now(), error: e.message, unpaired: e.status === 401 };
  }
  await ext.storage.local.set({ last });
  await setBadge(last.ok);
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
  const status = await call(server, token, "/api/extension/status");
  await ext.storage.local.set({ server, token, last: null });
  await ext.alarms.clear(SYNC);
  await ensureAlarm();
  return { status, last: await sync() };
}

async function forget() {
  const { server, token } = await settings();
  if (server && token) {
    await call(server, token, "/api/extension", { method: "DELETE" }).catch(() => {});
  }
  await ext.alarms.clearAll();
  await ext.storage.local.clear();
  await setBadge(true);
}

ext.runtime.onInstalled.addListener(ensureAlarm);
ext.runtime.onStartup.addListener(ensureAlarm);

ext.alarms.onAlarm.addListener(async (alarm) => {
  if (alarm.name !== SYNC && alarm.name !== SOON) return;
  try {
    await sync();
  } catch (e) {
    console.warn("YTarr: sending cookies failed", e);
  }
});

ext.cookies.onChanged.addListener(async ({ cookie, cause }) => {
  // Signing in or out of YouTube: tell YTarr soon (an alarm survives the worker stopping).
  if (cause === "overwrite" || !SIGN_IN_COOKIES.has(cookie.name)) return;
  if (!cookie.domain.endsWith("youtube.com")) return;
  try {
    const { server } = await settings();
    if (server) await ext.alarms.create(SOON, { delayInMinutes: 1 });
  } catch (e) {
    console.warn("YTarr: couldn't schedule a send", e);
  }
});

ext.runtime.onMessage.addListener((msg, _sender, reply) => {
  const run = {
    pair: () => pair(msg.server, msg.token),
    sync: () => sync(),
    forget: () => forget(),
  }[msg?.type];
  if (!run) return false;
  run().then(
    (result) => reply({ ok: true, result }),
    (e) => reply({ ok: false, error: e.message }),
  );
  return true; // reply comes later
});
