# YTarr

A self-hosted, Sonarr-style manager for YouTube. Subscribe to channels in a web UI; YTarr notices
new uploads, downloads them with [yt-dlp](https://github.com/yt-dlp/yt-dlp), and files them so
Plex shows each channel as a TV show: the channel avatar is the poster, one season per year, and
each video is an episode.

It also has an in-app player, cleanup rules, recommendations, and sign-in for the people you
share Plex with. Everything runs in one Docker container, with no YouTube API key needed. Jump to
[Install](#install-docker).

![The Overview page: videos you're partway through and new uploads from your channels](docs/screenshots/overview.png)

## Screenshots

| | |
| --- | --- |
| ![Watch page with the in-app player](docs/screenshots/watch.png) | ![Every downloaded video, with filters](docs/screenshots/videos.png) |
| **Watch** downloaded videos in the browser, with theater mode and Plex resume | **Videos**: everything you've downloaded, filtered by channel and status |
| ![Channel cards with thumbnails and unwatched counts](docs/screenshots/channels.png) | ![A channel page with its library and videos not downloaded yet](docs/screenshots/channel.png) |
| **Channels** with their latest upload and what you haven't watched | **A channel**: what you have, and what's on YouTube but not on your server |
| ![Cleanup rules running as dry runs](docs/screenshots/cleanup.png) | ![Users and custom roles](docs/screenshots/users.png) |
| **Cleanup** rules, with a preview of what each would remove | **Users** and **custom roles** |
| ![System health and scheduled jobs](docs/screenshots/system.png) | <img src="docs/screenshots/phone.png" alt="The Overview on a phone" width="260"> |
| **System**: health checks, scheduled jobs and yt-dlp | Works on phones too |

## Features (so far)

- Add a channel by `@handle`, channel URL, legacy `/c/` or `/user/` URL, or any video URL
- Choose which existing videos to fetch: none, the latest N, everything since a date, or all
- New uploads detected via RSS (hourly by default), plus a daily full sync that catches anything
  RSS misses and separates Shorts and livestreams from regular videos
- Download queue with retries and backoff. When YouTube shows a bot check, YTarr pauses all
  traffic instead of hammering it.
- yt-dlp updates itself daily (or on demand) without restarting the container
- A built-in PO token provider, so downloads keep working when YouTube asks yt-dlp for
  proof-of-origin tokens
- Tells you when a new YTarr release is out
- Optional cookies file for age-restricted or members-only videos
- Members-only videos are skipped unless you turn on "I'm a member" for that channel
- **Ignore watching** for a channel or playlist, e.g. music videos: it still downloads, but stays
  out of unwatched counts, Continue watching, Up next and cleanup rules about watching
- Skip videos by title (regex) or length, e.g. leave out multi-hour stream recordings
- SponsorBlock: mark sponsor, self-promo and other segments as chapters, or cut them out of the
  file
- Per-channel overrides of the global defaults: quality, container, Shorts, livestreams, title
  and length filters, SponsorBlock, channel membership, ignore watching, backfill, paused. After a change YTarr previews what it would mean for videos it has
  already found (queue these, unqueue those) and applies it only if you confirm.
- Per-video actions, one at a time or in bulk: download now, re-download (the old file stays
  until the new one lands), delete the file, ignore
- Import your YouTube subscriptions from a Google Takeout `subscriptions.csv`
- Activity log with filters; a System page with health checks, scheduled jobs (with "Run now"),
  yt-dlp version and disk space
- Nightly database backups, kept in the config folder and downloadable from the System page
- Live progress in the web UI
- An **Overview** of new and part-watched videos, a **Videos** page with everything you've
  downloaded, and an in-app player with theater mode that resumes where you left off in Plex
- The sidebar slides out of the way while you watch; move to the left edge to bring it back, or
  pin it to keep it open
- **Cast** a video to a Chromecast or Google TV from the watch page, with play, pause, seek and
  subtitles. Your place is kept, and you pick up where the TV stopped. Needs a Chrome-based
  browser and YTarr on HTTPS; MP4 files only.
- Each channel's page lists the videos on YouTube that you haven't downloaded, with a
  **Download** button for each (and **Find older videos** for the whole back catalogue)
- **Add video** for one-offs: paste a link and YTarr downloads just that video. If you don't have
  its channel, the channel is added without following it, so nothing else downloads until you
  choose **Follow** on its page.
- A **browser extension** that puts a YTarr button on YouTube's video pages, to download (or
  request) what you're looking at
- Follow a **playlist** (Add channel → **Playlist**): a creator's series, a music playlist, or a
  mix of creators. It becomes its own show in Plex, named after the playlist, and videos added to
  it later download too. Videos taken out of it stay on disk.
- Cleanup rules, Maintainerr-style: build conditions in the UI (age, days since download,
  duration, size, title, Short/livestream, channel, position in channel, channel size, free disk
  space) with nested all/any groups, and preview what a rule picks before saving it. Matched
  videos show as "Leaving soon" for a grace period first. "Keep" protects a video from every
  rule. New rules start as dry runs, and a log records every file cleanup removed.
- Plex (optional): scans a channel's folder as soon as videos arrive or go, reads what you've
  watched so rules can use it, keeps a "Leaving soon" collection, and serves Plex the channel
  and video details as a custom metadata provider
- Users: **Sign in with Plex** for anyone your Plex server is shared with (the owner is an
  admin). Everyone else gets a **For you** page and can request channels, playlists or single
  videos for an admin to approve, Seerr-style, or have them added automatically.
- Recommendations: channels you might like, from your YouTube Home feed, subscriptions and
  history (with your own YouTube cookies), your public YouTube playlists, and what you watch in
  Plex. Plus an "Up next" list of new, unwatched downloads from the channels you watch most.
- Notifications to Discord, ntfy, Telegram, email, Gotify, Pushover, Slack and 100+ other
  services (through [Apprise](https://github.com/caronc/apprise)), for new videos, failed
  downloads, channel requests, cleanups, problems, new users, yt-dlp updates and new YTarr releases
- Stats: library size over time, downloads and cleanup per day, the biggest channels and how
  much of each you've watched; per-channel stats (upload rhythm, typical length, uploads per
  month) on each channel's page

## Install (Docker)

```yaml
# docker-compose.yml
services:
  ytarr:
    image: ghcr.io/benjonesva/ytarr:latest
    container_name: ytarr
    restart: unless-stopped
    ports:
      - "8484:8484"
    user: "1000:1000"   # host uid:gid that should own config and downloaded files
    environment:
      TZ: "America/New_York"
    volumes:
      - ./config:/config        # database, cookies, yt-dlp updates
      - /path/to/media:/media   # videos land in /media/YouTube
```

```sh
docker compose up -d
```

Open `http://<server>:8484`. The first visit asks you to create the admin account.

Images are built for amd64 and arm64. `latest` follows `main`; each release gets its own tags (`1.2.3` and `1.2`), so you can pin `ghcr.io/benjonesva/ytarr:1.0` to stay on a release line. The System page shows which version and commit you're running and, once a day, asks GitHub whether a newer release is out (turn this off in Settings). The Dependencies page lists the third-party software in the image (Python and npm packages, Debian packages such as ffmpeg, and the Python and Deno runtimes) and checks it daily for known vulnerabilities. It sends package names and versions to [OSV.dev](https://osv.dev) and GitHub, and nothing else about your server; this can also be turned off in Settings. Nothing is built on your machine; `docker compose pull && docker compose up -d` updates to the newest image. To build from a checkout of this repo instead: `docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build`.

### Volumes

| Path | Contents |
|---|---|
| `/config` | `ytarr.db` (SQLite), `backups/`, `cookies.txt`, `ytdlp/` (self-updated yt-dlp), `secret.key` |
| `/media` | `YouTube/<Channel> [youtube-<id>]/…` (the folder name is configurable in Settings) |

The container never runs as root. Both folders must be writable by the `user:` you set (run
`id` on the host to find your uid and gid).

### Backups

Every night YTarr saves a zipped copy of its database to `/config/backups` and keeps the newest
seven (both adjustable in Settings). The System page has **Back up now** and a download link for
each backup. A backup holds every account and your Plex token, so store downloads somewhere
private. Cookies and `secret.key` are not included.

To restore: stop the container, unzip `ytarr.db` from the backup over `/config/ytarr.db`, and
start it again. A backup from an older YTarr version is upgraded on start.

## File layout

```
/media/YouTube/
  Blender [youtube-UCSMOQeBJ2RAnuFungnQOxLg]/
    show.jpg                 channel avatar (Plex poster)
    background.jpg           channel banner (Plex background)
    Season 2026/
      Blender - s2026e111001 - What's New in Blender 5.3! [pvUy69I_Xuk].mp4
      Blender - s2026e111001 - What's New in Blender 5.3! [pvUy69I_Xuk].jpg
      Blender - s2026e111001 - What's New in Blender 5.3! [pvUy69I_Xuk].info.json
```

- **Season** = upload year.
- **Episode** = `MMDD` + a two-digit number for that day (`e111001` = Nov 10, first upload). Plex's
  plain date-based naming merges two uploads from the same day into one episode; this scheme
  can't, and it still sorts by upload date. Numbers are assigned once and never change.
- The `[youtube-<channel id>]` and `[<video id>]` tags let YTarr and its Plex metadata provider
  match files reliably. Don't rename them.
- A followed playlist gets its own folder the same way (`Playlist name [youtube-PL…]`), with the
  playlist's thumbnail as its poster. Its episodes are numbered by upload date too, so reordering
  the playlist on YouTube never renames files. A video you already have under its channel stays
  there; one that was only listed under its channel, never downloaded, moves to the playlist.
- Playlists don't have a usable feed, so YTarr lists each followed playlist whole about every 6
  hours.

## Run natively (development, macOS or Linux)

Needs Python 3.12+, [uv](https://docs.astral.sh/uv/), Node 22+, ffmpeg, and ideally
[Deno](https://deno.com) (yt-dlp uses it to solve YouTube's player challenges).

```sh
# API on :8484
cd backend
YTARR_CONFIG_DIR=../.dev/config YTARR_MEDIA_DIR=../.dev/media YTARR_LOG_JSON=0 uv run ytarr

# UI on :5173, proxying /api to :8484
cd frontend
npm install
npm run dev
```

Tests:

```sh
cd backend
uv run pytest                 # unit tests
uv run pytest -m integration  # downloads a 17-second CC-BY clip from YouTube
```

## Configuration

Everything except the paths below is set in the web UI (**Settings**).

| Variable | Default | Purpose |
|---|---|---|
| `YTARR_CONFIG_DIR` | `/config` | Database, cookies, yt-dlp |
| `YTARR_MEDIA_DIR` | `/media` | Media root |
| `YTARR_PORT` | `8484` | HTTP port |
| `YTARR_TRUSTED_PROXIES` | private networks | Reverse proxies (addresses or networks, separated by commas) whose `X-Forwarded-*` headers YTarr believes. Set it if your proxy has a public address; `127.0.0.1` if you have none |
| `YTARR_LOG_LEVEL` | `INFO` | Log level |
| `YTARR_LOG_JSON` | `true` | JSON logs (set `false` for readable console logs) |
| `YTARR_POT_PORT` | `4416` | Loopback port of the built-in PO token server |

Logs never contain the admin password, cookies, or tokens.

YTarr's pages can only be shown in a frame by a page on the same address, so dashboards that embed
apps (Organizr, for example) need to open it in a new tab.

## PO tokens

YouTube asks some of its apps for a proof-of-origin (PO) token before it streams video. yt-dlp
can't make these on its own; without one, downloads can fail with 403 errors or come out in low
quality. The Docker image includes the
[bgutil PO token provider](https://github.com/Brainicism/bgutil-ytdlp-pot-provider), and YTarr
runs it inside the container, reachable only from inside it. Nothing to set up: the System page
shows whether it's working.

In **Settings → PO tokens** you can instead use a provider server you run yourself (version 2 of
bgutil; give its address as YTarr reaches it, e.g. `http://bgutil-provider:4416`), or turn tokens
off. When running natively there's no built-in server, so YTarr works without tokens unless you
point it at one.

## Plex

1. In Plex, create a **TV Shows** library on YTarr's `YouTube` folder (as Plex sees it, e.g.
   `/data/YouTube` if Plex mounts the media volume at `/data`).
2. In YTarr, open **Plex**. Enter the Plex URL, then **Sign in with Plex** (or paste an
   `X-Plex-Token`). **Connect and list libraries**, pick the library, check the folder path,
   turn on **Use Plex** and save.

YTarr then:

- **Scans** just the channel's folder after a download or delete, a few seconds later.
- **Reads watch history** (the server owner's) every hour, matching Plex items to videos by the
  `[video id]` in the file name. Cleanup rules gain **Watched in Plex**, **Plex play count** and
  **Days since watched in Plex**. Videos Plex hasn't scanned yet never match these.
- **Keeps a "Leaving Soon" collection** in that library with the videos cleanup rules will
  delete, and removes it when nothing is leaving.

### Metadata provider

Without it, Plex shows file names and embedded titles. With it, Plex gets channel descriptions,
avatars and banners, upload dates, video descriptions and thumbnails from YTarr, offline. It
needs a Plex Media Server with custom metadata providers (tested on 1.43.6).

1. On YTarr's **Plex** page, set **YTarr's address, as Plex sees it** if Plex reaches YTarr
   differently from your browser (e.g. `http://ytarr:8484` on a shared Docker network). Save.
2. Click **Add to Plex**. This registers the provider and creates an agent called **YTarr**.
   (By hand: Plex **Settings → Metadata Agents → Add Provider** with the provider URL, then
   **Add Agent** with YTarr as its primary provider.)
3. In Plex, edit the library, and under **Advanced** set the agent to **YTarr**. Then
   **Refresh All Metadata**.

The provider URL contains a secret, because Plex can't log in. **Make a new URL** replaces it
(then click **Add to Plex** again).

## Users and requests

- **Admins** do everything. The first account (password, set up on first run) is an admin, and
  so is the Plex server's owner when they sign in with Plex.
- **Sign in with Plex** appears on the login page once YTarr is connected to Plex with a token.
  People who can open your Plex server can sign in as **users**.
- **Invite-only** (on by default): new people can only join once an admin invites them. On the
  Users page, choose **Invite** and pick from your Plex friends or enter a Plex username or
  email. Turn it off on the Plex page (**Only people you invite**) to let anyone your server is
  shared with join. **Let people this Plex server is shared with sign in** turns sign-in off for
  everyone but admins.
- **Sign in with Plex only** (off by default, Plex page): hides the admin password form. You
  have to have signed in with Plex yourself to turn it on. If YTarr loses its Plex connection the
  password works again, and starting the container with `YTARR_PASSWORD_LOGIN=1` forces it back
  on if you're ever locked out.
- **Users** see the channel library, their **For you** page and their **Requests**. They can ask
  for a whole channel, a playlist, or one video (**Request a video**, or **Request** on a video in
  a channel's **Not downloaded yet** list). A request waits for an admin unless the admin turns
  on **auto-approve** for that person (Users page). Approving a playlist asks how much of it to
  download (an auto-approved one downloads all of it). An approved video downloads on its own;
  its channel is added unfollowed if YTarr didn't have it.
- **Custom roles** (Users page, **New role**) give people more without making them admins. Pick
  from: requests added automatically, review requests, manage channels, manage videos, queue and
  activity, cleanup, and stats. The server enforces each one, and the menu shows only what a
  person may open.
- **Signing out** ends that browser's session for good. The **Profile** page can also sign out
  every other browser, and change the admin password (which does the same). Both disconnect the
  browser extension. Sessions last 30 days at most. While YTarr is connected to Plex, people who
  lose access to your Plex server are signed out at the next Plex sync.
- After 5 wrong passwords in 5 minutes from one address, or 30 from everywhere, password sign-in
  pauses for a few minutes. Plex sign-in and people already signed in aren't affected.
- Removing someone deletes their requests, recommendations and saved cookies at once.

## Recommendations

Each person's **For you** page lists channels to add, with the reasons each was suggested, and
an **Up next** list of new downloads from the channels they watch most in Plex. They refresh every
12 hours, or on demand (at most every 10 minutes). Sources, strongest first:

1. **Your YouTube account** (optional, on your **Profile**): YouTube only shows your Home feed,
   subscriptions, liked videos and watch history when you're signed in, so YTarr needs your
   browser's YouTube cookies. Your Home feed is YouTube's own algorithm, so this source carries
   the most weight. Channels you subscribe to on YouTube that YTarr doesn't have get their own
   **Your YouTube subscriptions** list (all of them, with the ones you watch and like most
   first), so they don't crowd new discoveries out of the recommendations.
   See [Connecting your YouTube account](#connecting-your-youtube-account).
2. **Your public YouTube profile** (`@handle`): channels in your public playlists.
3. **What you watch in Plex** (Plex sign-in only): the channels you play most, then channels
   they mention in video descriptions (collaborations, shout-outs) and creators in their public
   playlists.

Channels already in YTarr, already requested, your own, and ones you dismissed are left out.

**About cookies:** they let anyone holding them act as your Google account on YouTube. YTarr
keeps only the YouTube and Google lines, stores them encrypted with the instance's secret key,
uses them only to read your feeds (never to download), never returns them through the API, and
deletes them when you press **Remove**. A separate browser profile or a secondary Google account
is a good idea. Cookies expire; YTarr says so on your profile when they stop working.

### Connecting your YouTube account

**The YTarr browser extension (easiest).** It keeps YTarr's copy of your YouTube cookies fresh
on its own: it sends them every 6 hours and whenever you sign in or out of YouTube.

On your **Profile**, pick your browser and follow the steps shown there:

1. **Download** the extension. Your copy is already connected to your account, so don't share it.
2. Unzip it into a folder you'll keep.
3. Load it: in Chrome, Edge, Brave or Opera, open the extensions page, turn on **Developer mode**,
   choose **Load unpacked** and pick the folder. In Firefox, open
   `about:debugging#/runtime/this-firefox`, choose **Load Temporary Add-on** and pick
   `manifest.json`. Firefox removes temporary add-ons when it restarts.

The page says when the extension has connected. Sign in to YouTube in that browser to share your
cookies. One browser is connected at a time: a new copy takes over when it first connects. If the
extension is installed but disconnected, use **Connect with a code** instead of downloading again.

**Updates.** Extensions loaded this way don't update themselves. When your YTarr has a newer
version, the icon shows a **↑** badge and its popup links to the download.

**Sending videos from YouTube.** Once connected, the extension can also send videos to YTarr:

- the **YTarr** button beside Like and Share on a video or Short, which also shows whether YTarr
  already has it
- right-click any video link on YouTube and choose **Send to YTarr**
- the YTarr icon in the toolbar, for the video in the current tab

If you're an admin or can manage videos, the video goes to the front of the download queue.
Otherwise it becomes a request, as if you'd made it on your **Requests** page. To show the
button's state, the extension asks your YTarr about each video you open; YTarr doesn't store or
log that.

The Profile page shows when the extension last sent cookies. **Disconnect** (in the extension or
on the Profile page) stops it; a new code replaces the old one. The extension
works only on youtube.com, sends only to your YTarr, and shows a **!** badge if sending cookies
fails.

**Or upload a `cookies.txt`.** Export youtube.com cookies with an extension such as "Get
cookies.txt LOCALLY" and upload the file. They last longest if you export them from a private
window and then close it without signing out. Uploaded cookies expire, so you'll need to upload
them again from time to time.

## Notifications

On the **Notifications** page, choose **Add**, pick a service and paste its URL (the dialog says
where to find it: a Discord webhook URL or an ntfy topic address work as they are). Tick the
events you want and **Send a test**. You can add as many targets as you like, each with its own
events.

- Several things at once (a channel's new uploads, a batch of failures) arrive as one message.
- **New video downloaded** covers new uploads only, not the back catalog of a channel you just
  added.
- **Problems** come from the System page's health checks: you hear when one appears and when it
  clears, not every five minutes while it lasts.
- URLs are stored encrypted (they hold webhook tokens and passwords) and shown masked.

## Stats

The **Stats** page (admins) shows the library's size over time, downloads and cleanup per day,
totals, and the biggest channels. Each chart has a **Table** view with the exact numbers. YTarr
records the library's size hourly; for the days before it started, the history is estimated from
the files on disk. Each channel's page shows its own numbers, which everyone can see.

## Credits

Design notes borrow lessons from [Youtarr](https://github.com/DialmasterOrg/Youtarr) (ISC); see
[docs/research/youtarr-lessons.md](docs/research/youtarr-lessons.md). How YTarr works and why is in
[docs/DESIGN.md](docs/DESIGN.md).

## License

[MIT](LICENSE)
