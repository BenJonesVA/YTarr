# Design brief: YTarr web UI

## What YTarr is

YTarr is a self-hosted app that manages YouTube subscriptions, in the same family as Sonarr and Radarr. You subscribe to channels and it downloads every new upload with yt-dlp. The files are laid out so that Plex shows each channel as a TV show, with seasons by upload year. Plex is the video player, so YTarr has no player of its own. Rules delete old videos after a grace period. People you share Plex with can sign in, request channels and get recommendations.

**Who uses it:** a home-server admin, often on a phone and often on a TV-room laptop. Admins check it now and then; they don't sit in it all day. Most visits are to answer "is it working, what's new, what's about to be deleted?"

**What I want from the redesign:** it should feel like a polished media app, not a generic admin panel. Video thumbnails and channel art should lead. It must stay dense enough for libraries of 100+ channels and 10k+ videos, work well on mobile, and use a dark theme first.

## Constraints (the design has to be buildable in this stack)

- React 19 SPA, **Mantine v9** components (`@mantine/core`, `@mantine/charts`, `@mantine/notifications`), **Tabler icons**, Recharts. Designs should map onto Mantine primitives and a Mantine `createTheme` (colors, radius, font, spacing, component default props). Custom CSS is fine, but no new UI framework.
- Current theme: `primaryColor: "red"`, `defaultRadius: "md"`, Inter, dark by default. You can change any of this; please hand back the result as theme tokens.
- Layout today is a Mantine `AppShell`: a 56px header and a 220px left navbar that collapses to a burger on mobile.
- Live data: download progress streams in over server-sent events, so percentages and speeds update in real time.
- Images available: channel avatar (square), channel banner (wide, often missing), video thumbnail (16:9). There is no in-app video playback.

## Roles and navigation

**Admin** sees, in order (badges in brackets):
Channels · For you · Requests (pending count) · Queue (active + queued count) · Cleanup (videos leaving soon) · Activity · Stats · System (health problems, red or orange) · Users · Plex · Notifications · Settings. At the bottom: profile (avatar + name), Log out, and a "YouTube is throttling; paused" warning when it applies.

**Regular user** (signs in with Plex) sees only: For you · Channels · Requests · Profile.

Navigation is long, so please propose grouping. For example: Library (Channels, For you, Requests), Downloads (Queue, Activity, Cleanup), Insights (Stats), Admin (System, Users, Plex, Notifications, Settings).

## Screens

| Screen | Purpose and contents |
|---|---|
| **Login / first-run setup** | "Welcome to YTarr" sets up the admin password. Sign-in offers "Sign in with Plex" (PIN flow in a popup) and/or username + password. |
| **Channels** (admin home) | Grid or list of subscribed channels with avatar, name, @handle, video counts by status, size on disk, last upload, and paused / terminated / sync-error states. Actions: Add channel (paste any YouTube URL or @handle), Import (Google Takeout CSV or the browser extension), bulk edit. |
| **Channel detail** | Banner + avatar header, description, stats (`ChannelStats` mini charts), and settings (quality, container, Shorts, livestreams, include/exclude regex, backfill: none / last N / since date / all, paused). Paginated, filterable video table with thumbnail, title, date, duration, kind (video, short, live, upcoming), status, size, resolution, Plex views, pinned ("Kept"), and "leaving on {date}". Per-video and bulk actions: download, redownload, delete, ignore, keep/unkeep, open on YouTube. |
| **For you** | For each user: "Up next in Plex" (continue watching), "Channels you might like" (recommendations with sample videos, plus Request and Not interested), and "Your YouTube subscriptions" (matched from their account). This is the most consumer-facing screen, so it should look like a streaming home page. |
| **Requests** | Channel requests from users, with status pending / approved / declined / added. Admins approve or decline; users see their own. Also a "Request channel" modal. |
| **Queue** | Downloads in progress with a live progress bar, speed and ETA; queued items; failed items with retry info (attempts, next attempt). Throttling state. |
| **Cleanup** | Tabs: **Rules** (list of rules with enabled toggle and dry run), **Recently downloaded**, **Log**. Shows a "Leaving soon" set of videos inside their grace period, each with a Keep action. |
| **Rule editor** | Visual condition builder (`RuleBuilder`): nested AND/OR groups of property / operator / value. Properties can be number, text, bool or channel, e.g. age, Plex views, last watched, channel. Also name, grace period (days), and a **Preview** of which videos match right now. This is the hardest interaction to design well. |
| **Activity** | Event log: discovered, downloaded, failed, deleted, cleanup, and so on, filterable. |
| **Stats** | Library size over time, downloads and cleanup per day, watched vs not watched, free space, time-range picker. |
| **System** | Health checks (info / warning / error), yt-dlp version with "update now", scheduled jobs and their last runs, cookies upload. |
| **Users** | Plex users who can sign in, invites, "People you share Plex with", per-user auto-approve of requests, role, remove. |
| **Plex** | Connection (URL, token, test), choosing the TV library, path mapping ("YTarr's folder, as Plex sees it"), metadata provider URL, collection name, watch-history polling. |
| **Notifications** | List of notifiers (service + URL, Apprise-style), per-event toggles ("Send a notification when…"), "Send a test". |
| **Settings** | Global defaults: quality, container, Shorts, livestreams, subtitles and languages, check intervals, simultaneous downloads, pauses and bandwidth limit, auto-update yt-dlp. |
| **Profile** | User's name and avatar, linked YouTube subscriptions, their requests. |

## Status vocabulary (needs a consistent color and icon system)

- Video status: `discovered`, `skipped` (with a reason), `queued`, `downloading`, `downloaded`, `failed`, `deleted`, `ignored`. Overlays: **Kept** (pinned), **Leaving on {date}**, watched in Plex.
- Channel: active, paused, terminated, syncing for the first time, sync error.
- Health: info / warning / error.
- Request: pending / approved / declined / added.

## Deliverables I'd like back

1. A design direction: a Mantine theme (palette including status colors, typography, radius, spacing) plus any component default props.
2. A redesigned app shell and navigation, desktop and mobile.
3. High-fidelity mockups, in priority order: **Channels**, **Channel detail**, **For you**, **Queue**, **Cleanup + Rule editor**, **Stats**, then System, Settings and the other admin forms as a shared "settings form" pattern.
4. Empty, loading and error states for Channels, Queue and For you (a first run has zero channels).
5. Reusable patterns: video row/card, channel card, status badge, stat tile, settings section, confirm-destructive dialog.

The code to read for real data shapes: `frontend/src/api.ts` (all types), `frontend/src/components/Layout.tsx` (navigation), `frontend/src/pages/*`.
