# YTarr design

[SPEC.md](../SPEC.md) sets the goals. This file records how we meet them and why. Update it when a
decision changes.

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
- **Deleted or ignored videos:** never queued again automatically. Rows are never removed, so the
  table works as the download archive.

**Failures are classified, not just retried.** Each failure is sorted into one of these groups:
- **Bot check / 429:** pauses *all* YouTube traffic (1 h, doubling, at most 24 h). It's per IP, so
  hammering it only makes things worse.
- **Private / removed / members-only / geo-blocked:** fails immediately.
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

## Phases

1. **Downloader core + minimal UI**: done.
2. **Full UI**: per-channel settings, video actions, activity/health, Takeout import.
3. **Cleanup rules (Maintainerr-style)**:
   - Rule groups with AND/OR conditions in the UI.
   - Matched videos are shown as "Leaving soon" for a grace period before deletion.
   - Pinned videos are never deleted.
   - New rules start in dry-run mode.
4. **Plex**:
   - Library refresh and path mapping.
   - Watch-state rule conditions and a "Leaving soon" collection.
   - Custom Metadata Provider at `/plex-provider`.
5. **Notifications and stats.**
