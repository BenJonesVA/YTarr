# SPEC: Self-hosted YouTube subscription manager with Plex integration

Project name: **YTarr**.

> **This is the original brief YTarr was built from, kept for history.** For how the app works
> today, see the [README](../README.md).
>
> **The goals below are what count; the design suggestions are not binding.** Decisions that
> differ from this spec are recorded in [DESIGN.md](DESIGN.md). Added goal: automatic
> cleanup of old videos using Maintainerr-style rules set up in the UI (phase 3). Plex
> integration moved to the last phase.

## Goal

A Sonarr/Radarr-style app for YouTube. I subscribe to channels in a web UI, it automatically
downloads new uploads, and the videos show up in Plex looking as close to YouTube as Plex allows:
each channel is a show, with its avatar as the poster, video thumbnails, titles, descriptions and
upload dates.

## Non-goals

- No in-app video player (Plex is the player).
- No multi-user accounts. One admin login is enough.
- No YouTube Data API key required. Everything comes from yt-dlp and RSS.

## Stack

- **Backend:** Python 3.12+, FastAPI, SQLite (SQLAlchemy or SQLModel), APScheduler for jobs.
  Use **yt-dlp as a Python library**, not by shelling out.
- **Frontend:** Simple server-rendered UI (Jinja2 + HTMX) or a small React/Vite SPA served by
  FastAPI. Keep it to one container.
- **Packaging:** A single Docker image plus `docker-compose.yml`. It must also run natively on macOS
  (`uv run` or similar) for development.
- **Config:** Environment variables plus a settings page stored in SQLite.

## Core features (MVP)

### Channels
- Add a channel by pasting any URL form (`/@handle`, `/channel/UC…`, `/c/…`, or a video URL).
  Resolve it to the canonical channel ID.
- On add, fetch channel metadata: name, description, avatar, banner.
- Per-channel settings (with global defaults):
  - Max quality (e.g. 1080p), container (mp4 or mkv)
  - Include Shorts? Include livestream VODs? (both default off)
  - Backfill: none / last N videos / since a date / everything
  - Retention: keep everything, or only the last N videos or N days (delete older files)
  - Title include/exclude filters (regex)
  - Paused toggle
- Optional: import subscriptions from a Google Takeout `subscriptions.csv`.

### Detection and downloading
- Poll each channel's RSS feed
  (`https://www.youtube.com/feeds/videos.xml?channel_id=…`) on a configurable interval
  (default 1 hour, with jitter) to detect new uploads cheaply.
- Use yt-dlp's channel listing for backfill and for catching anything RSS missed (RSS only shows
  about the last 15 videos). Run that full sync rarely (default daily).
- A download queue with concurrency limit (default 1–2), retries with backoff, and rate limiting
  to avoid throttling or bans.
- Optional cookies file upload for age-restricted or members-only content.
- Keep a download archive in the DB so nothing downloads twice.
- **Auto-update yt-dlp:** check for a new yt-dlp release daily and upgrade in place (pip), with a
  manual "update now" button and the current version shown in the UI. This is the single most
  important reliability feature.
- Every download also saves: `.info.json`, the video thumbnail (as jpg), and subtitles if available
  (optional setting).

### File layout (Plex-friendly)

```
/media/YouTube/
  {Channel Name} [youtube-{channel_id}]/
    show.jpg            # channel avatar (poster)
    background.jpg      # channel banner (fanart)
    Season {YYYY}/
      {Channel Name} - {YYYY-MM-DD} - {Title} [{video_id}].mp4
      {Channel Name} - {YYYY-MM-DD} - {Title} [{video_id}].jpg
      {Channel Name} - {YYYY-MM-DD} - {Title} [{video_id}].info.json
```

- Seasons are by upload year.
- Use Plex's date-based episode naming so Plex orders episodes by upload date even before the
  custom provider is involved.
- Handle two uploads on the same day (Plex date-based naming can merge them). Investigate and pick
  a fix, such as switching to `s{YYYY}e{MMDD}{NN}` numbering, and document the choice.
- Sanitize filenames for macOS, Linux and Windows.

### Plex integration

1. **Library refresh:** with a Plex URL and token in settings, trigger a partial scan of the
   channel's folder after each download (`/library/sections/{id}/refresh?path=…`).
2. **Custom Metadata Provider** (the "plugin"): Plex is removing legacy Python agents, so implement
   Plex's new **Custom Metadata Provider** HTTP API inside this same app (e.g. under
   `/plex-provider`).
   - Read the official docs first: https://developer.plex.tv/pms/#section/API-Info/Metadata-Providers
   - Use Plex's reference implementation as the model:
     https://github.com/plexinc/tmdb-example-provider
   - It is a **TV** provider. Match items using the `[youtube-{channel_id}]` folder tag and the
     `[{video_id}]` filename tag.
   - Mapping: channel → show (title, summary, avatar poster, banner art), year → season,
     video → episode (title, description as summary, upload date as originally-available date,
     thumbnail, duration, channel name as studio).
   - Serve all metadata and images from the local DB and files. Never call YouTube at match time,
     so metadata survives deleted videos.
   - Document in the README how to add the provider and agent in Plex
     (Settings → Metadata Agents → Add Provider → URL, then create an agent and assign it to a
     TV Shows library).

### Web UI
- **Channels:** grid of avatars with name, video count, last upload and status; add/edit/pause/delete.
- **Channel page:** videos list with status (downloaded / queued / skipped / failed) and actions
  (download now, re-download, delete, ignore).
- **Queue / Activity:** current downloads with progress, recent history, failures with error text
  and buttons to retry or remove (ignore) them.
- **Settings:** paths, defaults, intervals, Plex URL/token, cookies, yt-dlp version and update button.
- **Health:** last successful poll, disk space, yt-dlp version, Plex connectivity.

## Build phases

1. **Phase 1 – Downloader core:** DB models, channel add/resolve, RSS polling, queue, yt-dlp
   downloads into the file layout above, yt-dlp auto-update. Minimal UI. Docker Compose works.
2. **Phase 2 – Plex refresh + full UI:** library refresh, channel/queue/settings pages, filters,
   retention, backfill options.
3. **Phase 3 – Plex Custom Metadata Provider:** implement it, test it against a real Plex server,
   and write README setup steps.
4. **Phase 4 – Nice to haves:** Takeout import, notifications (e.g. ntfy or Discord webhook),
   per-channel stats.

Stop at the end of each phase so I can test before moving on.

## Quality bar

- Unit tests for URL resolution, filename building, filters, retention and provider responses.
- One integration test that downloads a short, permissively licensed test video end to end.
- Structured logging; no secrets (Plex token, cookies) in logs.
- README covering install (Docker and native macOS), configuration, and the Plex setup steps.

## My environment (fill in before starting)

- Plex runs on: ______ (Mac mini natively / Docker / other)
- Where the app will run: ______
- Media path for downloads: ______
- Plex version: ______ (Custom Metadata Providers need PMS 1.43.0 or newer)
