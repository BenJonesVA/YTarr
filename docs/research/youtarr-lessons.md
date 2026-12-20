# Lessons from Youtarr

[Youtarr](https://github.com/DialmasterOrg/Youtarr) (ISC license, v1.97.2 reviewed 2026-12-20) is a
mature Node/MariaDB app with the same goal as YTarr. We studied its notes on behaviors that are hard
to get right and kept the ones that apply to us. No code was copied.

## yt-dlp and YouTube

| Lesson | What YTarr does |
|---|---|
| yt-dlp needs a JS runtime (Deno) for YouTube, and `curl_cffi` to impersonate a browser for some requests (subtitles). | The image ships Deno, ffmpeg, and `yt-dlp[default,curl-cffi]`. |
| Self-updating yt-dlp must survive container recreation and run as a non-root user. | yt-dlp is updated into `/config/ytdlp` (a volume), with the image's copy as fallback. |
| yt-dlp rewrites its cookie file in place on exit. Several runs sharing one file corrupt it, and an exit-time save can undo a newer upload. | Each run gets its own throwaway copy of the uploaded cookies file. We never hand yt-dlp the original. |
| yt-dlp echoes bad cookie lines (with their values) in its error output. | We never log raw yt-dlp stderr from cookie runs, and all log lines go through a secret scrubber. |
| YouTube's bot check message uses a curly apostrophe (U+2019). | The error classifier matches it with or without the curly apostrophe. |
| Bot checks and HTTP 429 errors hit the IP, not the account. | A throttle detected in any run pauses *all* YouTube traffic with backoff (6 h, doubling, max 24 h). |
| When cookies are in use, YouTube's SABR experiment can strip formats to 360p. | When cookies are passed, we set the `player_client=default,mweb,web_safari` extractor args. |
| yt-dlp keeps only the *last* `--extractor-args` for each extractor key. | We build a single merged `youtube:` extractor-args dict. |
| A subtitle download error is printed as an ERROR, but the video still downloads. | Subtitle failures never fail a video if the media file exists. |
| A failed merge leaves large stream fragments in temp. | Downloads go to a per-job temp folder that is always deleted afterward. |
| Options that trim filenames can cut off the trailing `[video_id]`, which we rely on. | We build filenames ourselves, with a byte cap that never touches the id suffix. |
| Video ids come from output an uploader can influence (titles). | Only ids matching `^[A-Za-z0-9_-]{11}$` are accepted, and only `UC[A-Za-z0-9_-]{22}` channel ids. |

## RSS feeds and polling

| Lesson | What YTarr does |
|---|---|
| YouTube's RSS feeds are down about 1/6 of the time. | A failed or malformed feed counts as "no information", logged at info level, never an error. |
| RSS can't show title changes or livestreams that ended. | A quiet channel still gets a real yt-dlp listing every 24 h. |
| Tab playlists `UULF` (videos), `UUSH` (shorts) and `UULV` (lives) exist for every channel id (`UC…` → `UULF…`). | Shorts and livestreams are classified by which tab listing a video appears in. |
| "This channel does not exist" means terminated; "The playlist does not exist" means an empty tab. | A terminated channel is paused automatically; an empty tab is fine. |

## Files, deletion, safety

| Lesson | What YTarr does |
|---|---|
| A deleted video must stay deleted: a later rescan or full sync must not download it again. | Rows are never removed; `status=deleted` blocks re-queueing everywhere. |
| An unmounted drive looks exactly like "every file was deleted". | Before writing anything to the database about a missing file, we check that the media root exists and isn't empty. |
| Deletes must only touch the video's own files. | We delete by exact recorded paths and remove a folder only if it's empty. |
| Storage usage is better computed from recorded file sizes than by walking the disk. | We keep a `size_bytes` column and sum it in SQL. |
| A failed check for a protection guard must not let deletion proceed. | Cleanup fails closed: if computing pins or protected sets fails, the run aborts. |

## Plex (for phase 4)

| Lesson | What YTarr does |
|---|---|
| Youtarr's baseline is an "Other Videos" library with the Personal Media agent, plus `.nfo` sidecars and `poster.jpg`. | Our TV-show layout plus a custom provider is the main path; writing NFO files is a possible fallback. |
| Watch status: Plex returns the owner's state from section listings and other users' from play history. A missing row means *unknown*, not unwatched. | Phase 4 rules distinguish unknown from unwatched. |
| Match files by the trailing `[video_id]` token. | Same approach. |
