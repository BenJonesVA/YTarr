# YTarr design

[SPEC.md](SPEC.md), the original brief, sets the goals. This file records how we meet them and
why. Update it when a decision changes.

## Shape

One container, one process:

- **FastAPI backend** serving the API and the built React SPA.
- **SQLite** database (WAL mode), with Alembic migrations run at startup.
- **APScheduler** jobs, plus an in-process download queue.

```
frontend/   React + Vite + Mantine + TanStack Query (built into /app/static)
backend/ytarr/
  main.py           app factory, lifespan (migrations, queue, scheduler)
  worker.py         `python -m ytarr.worker`: downloads ONE video in its own process
  ytdlp_ops.py      `python -m ytarr.ytdlp_ops`: metadata calls in their own process
  ytdlp_path.py     puts the self-updated yt-dlp first on sys.path
  services/
    channels.py     add/resolve, tab sync, ingest + backfill decisions
    queue.py        dispatcher, outcome handling, retries, file finalizing
    poller.py       RSS round + full sync round
    library.py      paths, episode numbering, moving/deleting files
    naming.py       sanitising and file names (pure)
    errors.py       yt-dlp error classification and backoff (pure)
    ytdlp.py        subprocess runner, private cookie copies, global throttle
    ytdlp_manager.py  version check and install into /config/ytdlp
```

## Key decisions

**yt-dlp runs in a fresh subprocess for every call.** The spec asked for yt-dlp as a library. We
do import it as a library, but inside short-lived child processes. A running Python process can't
reload a package that was upgraded under it. With child processes, a daily `pip install --target
/config/ytdlp/versions/<v>` followed by an atomic swap of the `current` pointer takes effect on
the next download, with no restart. If the install fails, the old pointer stays. If the pointer is
missing, the copy bundled in the image is used.

**PO tokens come from a provider bundled in the image.** YouTube wants a proof-of-origin token on
stream requests from some clients (web, mweb and others); without one those downloads fail with
403s or drop to low quality. The `bgutil-ytdlp-pot-provider` yt-dlp plugin is a Python dependency,
and its HTTP server is built into the image (`/opt/bgutil-pot`) and run by YTarr with the Deno that
yt-dlp already needs, bound to 127.0.0.1 (`services/pot.py` restarts it if it dies). We chose that
over a required sidecar container so a plain `docker compose up` just works. The plugin sits in the
venv, outside the self-updated yt-dlp, so it keeps loading after yt-dlp updates. Its version is
pinned in both `pyproject.toml` and the Dockerfile's `BGUTIL_VERSION` (the plugin refuses a server
of another major version; a test keeps the two in step). Settings can point at an external server
instead, or turn tokens off (`youtube:fetch_pot=never`). The server's output is never logged,
because it prints the tokens it mints.

The server's npm packages install from `pot-server/`: upstream's `package.json` and
`package-lock.json`, with vulnerable packages moved to patched versions, since upstream releases
can lag behind advisories. When changing `BGUTIL_VERSION`, copy both files again from that
release's `server/` folder. To pick up fixes, run
`cd pot-server && npm audit fix --omit=dev --package-lock-only --ignore-scripts`. If a package
stays vulnerable, look for an `overrides` pin in `package.json` (2.0.2 pinned `basic-ftp`, which we
removed). Deno's own lockfile isn't used: Deno loads what npm installed.

**Detection is RSS first, listings second.** Polling a channel's feed is cheap and catches new
uploads quickly. The feed holds only about 15 entries and can't tell Shorts or lives apart, so an
unknown id triggers a small listing of the channel's `/videos`, `/shorts` and `/streams` tabs. A
full listing still runs at least daily to catch title changes, ended livestreams, and anything RSS
missed.

**What gets downloaded:**
- **First sync:** existing videos are queued only if the channel's backfill setting covers them.
  Everything else is recorded as `skipped / before subscription`.
- **Later syncs:** a newly seen video is queued if it passes the filters (Shorts, lives, title
  regexes).
- **Premieres and upcoming lives:** these are re-checked and queued once released.
- **Members-only videos:** skipped unless the channel's `member` option is on. Listings mark
  most of them, so no download is attempted; one the listing missed is skipped when its first
  attempt fails. If a later listing shows a marked video as public, it is re-evaluated.
- **Deleted or ignored videos:** never queued again automatically. Rows are never removed, so the
  table works as the download archive.

**Changing a channel's settings later.** Saving channel options only affects new uploads. The
save returns a preview of what re-applying them to already-known videos would do, and
`POST /api/channels/{id}/apply` does it:
- **What it touches:** only videos the settings decided: skipped for a filter or for being older
  than the backfill window, and automatically queued ones. Downloaded, failed, deleted, ignored,
  upcoming and manually queued videos are left alone.
- **Old vs new:** each video has a `backlog` flag, set when it came from the channel's first
  listing (or a deeper rescan) rather than arriving as a new upload. Dates can't decide this:
  Shorts listings carry no upload date at all. Turning Shorts on therefore queues only Shorts
  uploaded since subscribing, not the channel's whole Shorts history.
- **Backfill:** "latest N" ranks every video that passes the filters, downloaded ones included,
  so raising N queues the next-newest ones and lowering it unqueues the extras. If the new setting
  reaches further back than what was listed ("all", "since", or a larger N), apply lists the
  channel deeper first, in the background.

**Re-downloads keep the old copy until the new one lands.** The episode number is reused; if the
title changed, the new files get the new name and the old ones are deleted. If the re-download
fails for good, the video goes back to `downloaded` with the old file and an error note.

**Imports don't call YouTube up front.** A Takeout CSV already has each channel's id and title, so
importing creates the channels at once and the background sync then fetches artwork and video
lists one channel at a time, a few seconds apart.

**Failures are classified, not just retried.** Each failure is sorted into one of these groups:
- **Bot check / 429:** pauses *all* YouTube traffic (1 h, doubling, at most 24 h). It's per IP, so
  hammering it only makes things worse.
- **Private / removed / geo-blocked:** fails immediately.
- **Members-only:** skipped, unless the channel is marked as one you're a member of or someone
  asked for the video by hand; then it fails immediately.
- **Upcoming or live:** retried later at no cost to the video.
- **Anything else:** retried after 5 m, 20 m, 80 m and so on, up to 5 attempts.

**Episode numbering.** We use `s{YYYY}e{MMDD}{NN}`:
- **Why not plain date naming:** it merges same-day uploads in Plex.
- **How `NN` is assigned:** it's the next free number for that channel and day, given when the
  download finishes. A database unique constraint backs it.
- **Stable:** numbers are never reused or renumbered.
- **Trade-off:** two videos from the same day may be numbered in download order rather than
  upload order.

**Channel folders are fixed when the channel is added.** A channel that renames itself keeps its
folder (`folder_name` column), so nothing moves and Plex doesn't see a new show. The
`[youtube-<id>]` tag ties the folder to the channel.

**Safety:**
- **Cookies:** every yt-dlp run gets a private temp copy of the uploaded cookies file, because
  yt-dlp rewrites it on exit.
- **Logs:** raw yt-dlp stderr is never logged, since it can echo cookie lines, and every log line
  goes through a scrubber.
- **Deletes:** only the exact files recorded for a video are deleted, and only inside the media
  root.

**Cleanup rules.**
- **Format:** a rule is a tree of all/any groups and conditions, stored as JSON on `RuleGroup`.
  It's validated by the same Pydantic schema the API uses: known property, an operator that fits
  its type, a value of the right type, a valid regex, at most 4 levels deep. Empty groups aren't
  allowed, so a rule can't match everything by accident.
- **Oldest first, counting picks as gone:** candidates (downloaded, not kept) are walked oldest
  first. Each pick is subtracted from its channel's size and added to free disk space before the
  next video is tested. That makes "channel size more than 50 GB" and "free space less than
  100 GB" mean "remove the oldest until that's no longer true", with no separate "free space"
  rule type.
- **Several rules:** live rules run in id order on one shared picture of the disk, so two
  overlapping size rules don't both remove the same gigabytes. Dry-run rules run afterwards on a
  copy and change nothing. The editor's preview runs one rule on its own, so it can differ from a
  real run when rules overlap.
- **Grace period:** a pick gets `leaving_at = now + grace_days` and `leaving_rule_id`. Files
  go on the first run after that time, but only if a live rule still picks the video. Anything
  that stops matching, is kept, or is deleted or re-downloaded by hand loses the mark. Changing a
  rule's grace period restarts the countdown for the videos it marked.
- **When marks change:** saving or deleting a rule, or un-keeping a video, runs a pass that
  only updates marks (`delete=False`), so the UI is current at once. Deleting files happens only
  in the scheduled job or its "Run now".
- **Unmounted media:** if the media folder looks unmounted, the run refuses to start, and the
  System page shows the failure.
- **Schedule:** the job runs every `cleanup_interval_hours` (24 by default). The interval
  continues from the last run, so frequent restarts don't keep postponing it.
- **Records:** a deleted video's row stays with status `deleted` and `removed_reason`
  "rule: <name>", so it's never downloaded again. `CleanupEvent` keeps a log that outlives the
  rule and the channel.

**Plex.**
- **Settings** live in their own row (`plex`), apart from the app settings, because they hold the
  token. The API never returns the token or the provider secret's raw value except inside the
  provider URL; logs mask both.
- **Scans:** `library.finalize_files` and `library.delete_paths` note changed paths
  (`plex/changes.py`, no imports, cheap to call). A 15-second job maps them to channel folders
  as Plex sees them (`library_path` + the channel folder) and asks for one partial scan per
  folder, so a burst of downloads costs one scan.
- **Watch state:** the `plex_sync` job lists every episode in the section (paged) and matches
  `Part.file` to videos by the `[video id]` in the name, so path mapping can't break it. Videos
  not found are reset to unknown (`plex_views = None`), and the rule engine never matches
  unknown values. Turning Plex off or switching library forgets watch state, so rules can't act
  on stale data. Only the owner's state is read (the token's account).
- **Collection:** mirrors videos with `leaving_at` that have a Plex rating key. Cleanup runs,
  keeps and deletes flag it dirty; the 15-second job then adds and removes the difference, and
  deletes the collection when it would be empty. The hourly sync also reconciles it.
- **Metadata provider** (`/plex-provider/{secret}`, outside the login): identifier
  `tv.plex.agents.custom.ytarr`; a channel is a show (`c-<channel id>`), a year a season
  (`s-<year>-<channel id>`), a video an episode (`v-<video id>`). Only downloaded videos are
  listed. Matching uses the `[video id]` or `[youtube-<channel id>]` in the file name Plex sends,
  then falls back to title plus season and episode numbers, or the air date. Image URLs point
  back at the provider (`/images/...`), built from the address Plex used, so Plex fetches
  artwork from local files. Plex's scanner reads `s2026e111001` as season 2026, episode 111001,
  so the numbering needed no change.
- **"Add to Plex"** uses the endpoints Plex Web uses: `POST /media/providers/metadata?uri=`, and
  `POST /media/providers/metadata/group?title=&primaryIdentifier=` for the agent. Switching a
  library's agent is left to the user in Plex, since it re-matches their library.

**Users, requests and recommendations.**
- **Accounts:** one `user` table replaces `adminuser` (migration 0005 copies the old admin over).
  The session cookie holds a secret naming a `loginsession` row (stored hashed); signing out
  deletes the row. Every request re-reads the row and the user, so removing or demoting
  someone takes effect at once. `require_admin` guards every management route; regular users
  can read channels and the event stream and use their own profile, requests and
  recommendations. A test walks the OpenAPI schema to check every other route answers 403.
- **Response headers:** `headers.py` adds a Content-Security-Policy, `nosniff`, a referrer policy
  and a frame rule to every response. Scripts may come only from YTarr and Google's Cast SDK, so
  a new outside script, style or API host has to be added there. `/api/docs` has a looser policy
  for Swagger UI. HSTS is left to the HTTPS proxy.
- **Sign in with Plex:** the plex.tv PIN flow (`plex/tv.py`). The PIN id is stored in the
  browser's session, so only the browser that started a sign-in can finish it, and only once.
  With the token, YTarr asks plex.tv who the account is (`/api/v2/user`) and whether its
  resources include our server's `machineIdentifier` (`owned` means owner). The token is then
  dropped. The owner is an admin; shared users become users unless shared sign-in is off. The
  server id is cached so a brief Plex outage doesn't block sign-in.
- **Requests:** one row per user and channel. Approving runs the normal add-channel path and
  settles every open request for that channel; a request for a channel YTarr has is marked
  `added`.
- **Recommendations** (`services/recommend.py`): each source adds weighted votes for channels in
  a pool keyed by channel id (or @handle until resolved). Weights: Home feed 3 per video,
  YouTube subscription 5 per channel, YouTube history 2 per video, own playlists 2 per video,
  description mentions 1.5, other channels' playlists 1. Several different reasons multiply the
  score. The top candidates are resolved with `channel_info` (at most 12 calls a refresh) and
  cached across users in the `channel_meta_cache` setting. Plex history comes from
  `/status/sessions/history/all` with the owner token: the owner is account 1, shared users their
  plex.tv id; plays are matched to videos by rating key, with a 30-day half-life.
- **YouTube account feeds:** `:ytrec` (Home, 3 per video), `https://www.youtube.com/feed/channels`
  (every subscription, 5 each; falls back to the `:ytsubs` uploads feed if that page fails),
  `:ytsubs` (sample videos), `:ytfav` (liked videos, 2.5 per video) and `:ythis` (history, 2 per
  video). Only an empty Home feed counts as signed-out; any other feed failing is skipped.
  Subscriptions are saved outside the 40-slot cap (up to 500) and returned as their own list;
  look-ups skip candidates a feed already described fully, and resolve discoveries first.
- **YouTube cookies:** per-user `cookies.txt`, filtered to YouTube/Google lines, encrypted with
  Fernet (key derived from `secret.key`), passed to yt-dlp as a throwaway temp file for feed
  calls only. Validated on upload with a one-item `:ytrec` fetch (an empty Home feed means
  YouTube didn't treat them as signed in).
- **Invites:** with `invite_only` (default on), a shared Plex account that isn't a user yet must
  match an invite: a `User` row with no Plex id and no password whose `plex_username` or
  `plex_email` matches the account (or one created with its Plex id from the owner's
  `plex.tv/api/users`, which lists the people the server is shared with). Accepting binds the
  Plex id; existing users are never affected. The recommendations job skips invites that haven't
  signed in.
- **Plex only:** `plex_only` refuses `POST /api/auth/login` (403) and `/api/auth/state` reports
  `password_login: false` so the form is hidden. It can only be turned on by an admin with a
  Plex id, it lapses while Plex has no URL or token, and `YTARR_PASSWORD_LOGIN=1` overrides it.
  Existing sessions and the browser extension's token are unaffected.
- **Browser extension** (`extension/`, MV3 for Chrome and Firefox): pairs with a bearer token,
  stored as a sha256 hash. `POST /api/me/extension/download` zips a copy for one browser family
  with the server address and token in `connection.json`, the server in its host permissions, and
  only that browser's `background` entry. That token is held as `ext_next_hash` and replaces the
  current one on first use, so a download that is never installed breaks nothing. A `ytarr:` code
  with the same contents can be pasted instead, and replaces the old token at once. The status
  reply carries the version the server hands out, so an outdated copy can say so; bump
  `version` in `extension/manifest.json` with every change to it. It reads only `youtube.com` cookies and posts them to
  `/api/extension/cookies` every 6 hours and a minute after the sign-in cookies change. The
  server converts them to `cookies.txt` and re-validates only when they changed. The YTarr
  address is an optional host permission granted at pairing, so the extension can reach the
  server without CORS. Bad tokens are rate-limited in their own bucket, so a stale extension
  can't lock its owner out of the password login.
  It also sends videos (page button, right-click menu, popup): `POST /api/extension/videos`
  answers 202 at once and adds the video in the background, because a yt-dlp lookup can take
  minutes; the extension polls `GET /api/extension/videos/{id}` while the state is `adding`.
  People with the `videos` permission queue it directly, others file a request. In-flight adds
  and recent failures are kept in memory only. The page script gets no token: it asks the
  background script, which accepts pairing and cookie messages only from the extension's own
  pages. State checks are left out of the access log, since they'd show what people watch.
- **Notifications** (`services/notify.py`): `Notifier` rows hold an Apprise URL (Fernet
  encrypted, shown through Apprise's privacy mode) and a list of events. `notify.emit` only
  appends to an in-process list, so it is safe inside transactions and from any thread; the
  `notify` job flushes every 30 s, merging same-event messages into one ("12 new videos") and
  sending with `async_notify`. Failures are captured from Apprise's log into `last_error` and
  never reach the caller. Downloads flagged `backlog` don't notify. The `notify_health` job runs
  the health checks every 5 minutes and emits only when a (source, level) pair appears or
  clears; the seen set is stored in settings so a restart doesn't repeat alerts.
- **Stats** (`services/stats.py`): `StatSnapshot` keeps one row per UTC day (channels, videos and
  bytes on disk, watched, free space), upserted hourly. The first snapshot back-fills up to a
  year from the `downloaded_at` of files on disk (an estimate: deleted files are gone from it).
  Downloads per day come from `Video.downloaded_at`, cleanup from `CleanupEvent`, failures from
  error-level download activity. Per-channel stats count uploads per month over every known
  video, downloaded or not. Charts use `@mantine/charts`, loaded lazily, with a table view.
- **What doesn't work:** YouTube removed the channels tab, and yt-dlp doesn't list a channel's
  featured channels, so "related channels" come from mentions and playlists instead. A handle
  alone can't reach someone's subscriptions or likes (private by default); that needs cookies.

**Watching in YTarr.** The spec ruled out an in-app player; we now have one, because the owner
wanted to watch here as well as in Plex. Plex is still the main player. The browser plays the
library file directly from `GET /api/videos/{id}/stream`, which answers Range requests so seeking
works. Nothing is transcoded, so MKV, or AV1 on Safari, may not play; the page then explains why
and offers the file and Plex. Subtitles are converted from SRT to WebVTT on the fly.
- **Watch state belongs to the Plex owner.** Plex's `viewOffset` is stored as `video.view_offset`.
  The in-app player reports its position for the admin only, every 15 s and on pause or leave.
  Past 90 % it counts as watched. Each report is passed on to Plex (`/:/progress`,
  `/:/scrobble`) when the video has a rating key. Other users' viewing is not recorded, since
  their Plex accounts aren't ours to write to.
- **Ignore watching** (`channel.ignore_watching`, for playlists too) is for things like music
  videos. Their stored watch state is kept and still synced from Plex, so the option can be undone,
  but it is hidden from the API, left out of counts, feeds and Up next, and unknown to cleanup
  rules, so rules about watching never match. The in-app player doesn't record or report plays.
- **"New"** means downloaded in the last 24 hours and not watched, rather than uploaded recently:
  it marks what's new to the library.

**Overview.** The admin's home page (`/`). Channels moved to `/channels`. It brings together the
overview summary (`GET /api/overview`), the library feed (`GET /api/videos` with filters `new`,
`continue`, `unwatched`, `shorts`, `lives`, plus a channel and a title search), Leaving soon, the
queue and the health checks. A health check also warns 14 days before the uploaded cookies'
YouTube sign-in expires, using the earliest expiry among the sign-in cookies.

## Phases

1. **Downloader core + minimal UI**: done.
2. **Full UI**: per-channel settings, video actions, activity/health, Takeout import: done.
3. **Cleanup rules (Maintainerr-style)**: rule builder with nested all/any groups, live
   preview, "Leaving soon" grace period, Keep (pin), dry runs, cleanup log: done.
4. **Plex**: partial scans with path mapping, watch-state rule conditions, a "Leaving soon"
   collection, plex.tv sign-in, and a custom metadata provider with one-click "Add to Plex":
   done.
5. **Users and recommendations**: Sign in with Plex (owner = admin, shared users = users),
   Seerr-style channel requests with per-user auto-approve, per-user YouTube profile and
   encrypted cookies, "For you" recommendations and an "Up next" list: done.
6. **Notifications and stats**: Apprise notifications with per-target events, grouped bursts
   and health-change alerts; a Stats page and per-channel stats: done.
7. **Overview and player**: the new look (theme, grouped sidebar), an Overview home page, a
   Videos library with search, an in-app player that resumes and syncs progress with Plex, and
   a warning before cookies expire: done.
