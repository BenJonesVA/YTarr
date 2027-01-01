import type { Perm } from "./auth";
// Typed client for the YTarr API.

export type VideoStatus =
  | "discovered"
  | "skipped"
  | "queued"
  | "downloading"
  | "downloaded"
  | "failed"
  | "deleted"
  | "ignored";

export type BackfillMode = "none" | "last_n" | "since" | "all";

export type SourceKind = "channel" | "playlist";

export interface Channel {
  id: string;
  /** A followed playlist is its own show, stored and shown like a channel. */
  kind: SourceKind;
  name: string;
  /** A playlist's: its owner's @handle. */
  handle: string | null;
  /** A playlist's owner. */
  owner_name: string | null;
  description: string;
  folder_name: string;
  has_avatar: boolean;
  has_banner: boolean;
  max_height: number | null;
  container: string | null;
  include_shorts: boolean | null;
  include_lives: boolean | null;
  title_include: string | null;
  title_exclude: string | null;
  min_minutes: number | null;
  max_minutes: number | null;
  sponsorblock: SponsorBlockMode | null;
  backfill_mode: BackfillMode;
  backfill_value: string | null;
  /** You're a member of the channel; if not, its members-only videos are skipped. */
  member: boolean;
  /** Don't track what's watched here: no unwatched count, progress or watch-based cleanup. */
  ignore_watching: boolean;
  paused: boolean;
  followed: boolean;
  terminated: boolean;
  initial_sync_done: boolean;
  added_at: string;
  last_rss_at: string | null;
  last_sync_at: string | null;
  sync_error: string | null;
  counts: Partial<Record<VideoStatus, number>>;
  size_bytes: number;
  /** Newest downloaded upload. */
  last_upload: string | null;
  /** Newest upload seen on YouTube, downloaded or not. */
  last_seen_upload: string | null;
  latest_video_id: string | null;
  unwatched: number;
  /** When every video on the channel was last listed, not just the newest. */
  listed_all_at: string | null;
  /** A full listing is running now. */
  listing_all: boolean;
}

export interface Video {
  id: string;
  channel_id: string;
  channel_name?: string;
  title: string;
  published_at: string | null;
  published_exact: boolean;
  duration: number | null;
  kind: "video" | "short" | "live" | "upcoming";
  status: VideoStatus;
  skip_reason: string | null;
  members_only: boolean;
  season: number | null;
  episode: number | null;
  file_path: string | null;
  size_bytes: number;
  height: number | null;
  downloaded_at: string | null;
  attempts: number;
  next_attempt_at: string | null;
  error: string | null;
  pinned: boolean;
  leaving_at: string | null;
  leaving_rule_id: number | null;
  removed_reason: string | null;
  plex_rating_key: string | null;
  plex_views: number | null;
  plex_last_viewed_at: string | null;
  /** Seconds into the video where the owner stopped; null when not started or finished. */
  view_offset: number | null;
  /** Its channel ignores watching, so the watch fields above are null. */
  ignore_watching: boolean;
}

/** A video from the library feed: downloaded, with its channel's name. */
export interface FeedVideo extends Omit<Video, "channel_name"> {
  channel_name: string | null;
  is_new: boolean;
}

export interface FeedPage {
  total: number;
  items: FeedVideo[];
}

export type FeedFilter = "all" | "new" | "continue" | "unwatched" | "shorts" | "lives";

export interface VideoDetail extends FeedVideo {
  description: string;
  playable: boolean;
  subtitles: string[];
  container: string | null; // file extension: mp4, mkv, webm
  channel_handle: string | null;
  channel_has_avatar: boolean;
}

/** Signed links a TV can open without the session cookie, relative to the site's address. */
export interface CastLink {
  stream_url: string;
  content_type: string;
  thumb_url: string;
  subtitles: { lang: string; url: string }[];
  codec: string | null;
  warning: string | null;
  expires_in: number;
}

export interface SearchResult {
  channels: { id: string; name: string; handle: string | null; has_avatar: boolean }[];
  videos: FeedVideo[];
}

export interface Overview {
  channels: number;
  downloaded: number;
  new_this_week: number;
  leaving_this_week: number;
  pending_requests: number;
  last_check: string | null;
  next_check: string | null;
  plex: "connected" | "error" | null;
  ytdlp: string | null;
  problems: HealthCheck[];
}

export interface Progress {
  id: string;
  title?: string;
  channel?: string;
  status: string;
  downloaded?: number | null;
  total?: number | null;
  speed?: number | null;
  eta?: number | null;
}

export interface QueueState {
  paused_reason: string | null;
  throttled_until: string | null;
  active: Progress[];
  queued_total: number;
  queued: Video[];
  failed: Video[];
  recent: Video[];
}

export interface ActivityEvent {
  id: number;
  ts: string;
  level: "info" | "warning" | "error";
  kind: string;
  message: string;
  channel_id: string | null;
  video_id: string | null;
}

export type SponsorBlockMode = "off" | "mark" | "remove";

export const SPONSORBLOCK_CATEGORIES: { value: string; label: string }[] = [
  { value: "sponsor", label: "Sponsors" },
  { value: "selfpromo", label: "Self promotion" },
  { value: "interaction", label: "Like / subscribe reminders" },
  { value: "intro", label: "Intros" },
  { value: "outro", label: "End cards and credits" },
  { value: "preview", label: "Previews and recaps" },
  { value: "hook", label: "Hooks and greetings" },
  { value: "filler", label: "Filler tangents" },
  { value: "music_offtopic", label: "Non-music in music videos" },
];

export const SPONSORBLOCK_MODES: { value: SponsorBlockMode; label: string }[] = [
  { value: "off", label: "Off" },
  { value: "mark", label: "Mark as chapters" },
  { value: "remove", label: "Cut out of the file" },
];

export interface Settings {
  library_subdir: string;
  max_height: number;
  container: "mp4" | "mkv";
  include_shorts: boolean;
  include_lives: boolean;
  title_include: string | null;
  title_exclude: string | null;
  min_minutes: number | null;
  max_minutes: number | null;
  sponsorblock: SponsorBlockMode;
  sponsorblock_categories: string[];
  write_subtitles: boolean;
  subtitle_langs: string;
  rss_interval_minutes: number;
  full_sync_hours: number;
  concurrency: number;
  download_gap_seconds: number;
  sleep_requests_seconds: number;
  rate_limit: string | null;
  ytdlp_auto_update: boolean;
  pot_provider: "builtin" | "external" | "off";
  pot_url: string | null;
  update_check: boolean;
  dependency_check: boolean;
  backup_enabled: boolean;
  backup_keep: number;
  cleanup_interval_hours: number;
  cookies_present: boolean;
  cookies_expire_at: string | null;
}

export interface ReleaseInfo {
  current: string;
  commit: string | null;
  enabled: boolean;
  latest: string | null;
  url: string;
  update_available: boolean;
  last_check: string | null;
  last_error: string | null;
}

export interface SystemInfo {
  version: string;
  release: ReleaseInfo;
  ytdlp: {
    installed?: string;
    latest?: string;
    last_check?: string;
    updated_at?: string;
    last_error?: string | null;
    updating: boolean;
    source: "bundled" | "updated";
  };
  pot: {
    mode: "builtin" | "external" | "off";
    status: "off" | "missing" | "starting" | "running" | "unreachable" | "failed";
    version: string | null;
    error: string | null;
    since: string | null;
    url: string | null;
    bundled: boolean;
  };
  media_dir: string;
  library_dir: string;
  media_available: boolean;
  disk: { total: number; free: number; used: number } | null;
  throttled_until: string | null;
  queue_paused_reason: string | null;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

function errorMessage(detail: unknown, fallback: string): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d: { loc?: unknown[]; msg?: string }) => {
        const field = d.loc?.filter((p) => p !== "body").join(".");
        return field ? `${field}: ${d.msg}` : (d.msg ?? "");
      })
      .join("; ");
  }
  return fallback;
}

async function request(path: string, init: RequestInit): Promise<Response> {
  const headers = new Headers(init.headers);
  if (init.body && !(init.body instanceof FormData))
    headers.set("Content-Type", "application/json");
  const res = await fetch(path, { ...init, headers, credentials: "same-origin" });
  if (!res.ok) {
    let detail: unknown;
    try {
      detail = (await res.json()).detail;
    } catch {
      /* not JSON: a proxy such as Cloudflare can swap its own page in for YTarr's error */
    }
    if (res.status === 401 && !path.startsWith("/api/auth")) {
      window.dispatchEvent(new Event("ytarr:unauthorized"));
    }
    // HTTP/2 has no status text, so never rely on it alone.
    const fallback = `The server answered ${res.status} ${res.statusText}`.trim();
    throw new ApiError(res.status, errorMessage(detail, fallback));
  }
  return res;
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await request(path, init);
  return (res.status === 204 ? undefined : await res.json()) as T;
}

/** POST for a file, handed to the browser as a download. */
export async function postDownload(path: string, body: unknown, filename: string): Promise<void> {
  const res = await request(path, { method: "POST", body: JSON.stringify(body) });
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

export const post = <T>(path: string, body?: unknown) =>
  api<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });
export const put = <T>(path: string, body: unknown) =>
  api<T>(path, { method: "PUT", body: JSON.stringify(body) });
export const patch = <T>(path: string, body: unknown) =>
  api<T>(path, { method: "PATCH", body: JSON.stringify(body) });
export const del = <T>(path: string) => api<T>(path, { method: "DELETE" });

export type VideoAction = "download" | "redownload" | "delete" | "ignore" | "pin" | "unpin";

export interface ChannelChanges {
  queue: number;
  skip: number;
  reclassify: number;
  queue_examples: string[];
  skip_examples: string[];
  needs_listing: boolean;
}

export interface BulkResult {
  done: number;
  skipped: { id: string; reason: string }[];
  freed_bytes: number;
}

export type Severity = "critical" | "high" | "moderate" | "low" | "unknown";

export interface DepPackage {
  name: string;
  version: string;
  component: string;
  ecosystem: string;
  direct: boolean;
  dev: boolean;
  via: string[];
}

export interface DepFinding {
  id: string;
  aliases: string[];
  summary: string;
  severity: Severity;
  component: string;
  ecosystem: string;
  pkg: string;
  version: string;
  direct: boolean;
  dev: boolean;
  via: string[];
  fixed: string | null;
  url: string;
  published: string | null;
  ignored?: { reason: string; at: string } | null;
}

export interface DepRuntime {
  name: string;
  running: string;
  latest: string | null;
  eol: string | null;
  is_eol: boolean;
  behind: boolean;
  error: string | null;
}

export interface DepAudit {
  checked_at: string | null;
  last_success?: string | null;
  ok?: boolean;
  error?: string | null;
  packages: DepPackage[];
  findings: DepFinding[];
  os_unfixed?: Record<string, number>;
  runtimes?: DepRuntime[];
}

export interface Dependencies {
  enabled: boolean;
  running: boolean;
  components: Record<string, string>;
  audit: DepAudit | null;
}

export interface HealthCheck {
  level: "error" | "warning" | "info";
  source: string;
  message: string;
  link: string | null;
}

export interface BackupList {
  dir: string;
  running: boolean;
  items: { name: string; size_bytes: number; created_at: string }[];
}

export interface JobInfo {
  id: string;
  name: string;
  running: boolean;
  next_run: string | null;
  last: {
    started_at: string;
    finished_at: string;
    seconds: number;
    ok: boolean;
    error: string | null;
    summary: string | null;
  } | null;
}

export interface ImportRow {
  id: string;
  name: string;
  subscribed: boolean;
}

// ---- cleanup rules ----

export type PropType = "number" | "text" | "bool" | "channel";

export interface RuleProp {
  id: string;
  label: string;
  type: PropType;
  unit: string;
  help: string;
  group: string;
}

export interface RuleCatalog {
  properties: RuleProp[];
  operators: Record<PropType, Record<string, string>>;
}

export interface RuleCond {
  type: "cond";
  prop: string;
  op: string;
  value: number | string | boolean | string[] | null;
}

export interface RuleNode {
  type: "group";
  match: "all" | "any";
  items: (RuleCond | RuleNode)[];
}

export interface RuleInput {
  name: string;
  enabled: boolean;
  dry_run: boolean;
  channel_ids: string[];
  grace_days: number;
  conditions: RuleNode;
}

export interface Rule extends RuleInput {
  id: number;
  created_at: string;
  updated_at: string;
  last_run_at: string | null;
  last_matched: number;
  last_matched_bytes: number;
  leaving_count: number;
  leaving_bytes: number;
}

export interface VideoList {
  count: number;
  bytes: number;
  items: (Video & { rule_name?: string | null })[];
}

export interface CleanupEvent {
  id: number;
  ts: string;
  video_id: string;
  channel_id: string;
  channel_name: string;
  title: string;
  rule_id: number | null;
  rule_name: string;
  bytes_freed: number;
}

export interface JobRun {
  started_at: string;
  finished_at: string;
  seconds: number;
  ok: boolean;
  error: string | null;
  summary: string | null;
}

export interface PlexSettings {
  enabled: boolean;
  url: string;
  token?: string | null; // write-only: sent to change it, never returned
  token_set: boolean;
  section_id: string | null;
  library_path: string;
  ytarr_url: string;
  scan_after_changes: boolean;
  sync_minutes: number;
  leaving_collection: boolean;
  collection_name: string;
  allow_shared_users: boolean;
  invite_only: boolean;
  plex_only: boolean;
  configured: boolean;
  provider_url: string;
  library_subdir: string;
  last_sync: JobRun | null;
}

export interface PlexSection {
  id: string;
  title: string;
  type: string;
  agent: string | null;
  locations: string[];
  library_path: string | null;
}

export interface PlexTest {
  server: {
    name: string | null;
    version: string | null;
    machine_id: string | null;
  };
  sections: PlexSection[];
}

// ---- users, requests, recommendations ----

export interface UserRow {
  id: number;
  name: string;
  role: "admin" | "user";
  role_id: number | null;
  role_name: string;
  permissions: Perm[];
  thumb: string | null;
  plex: boolean;
  plex_username: string | null;
  plex_owner: boolean;
  local: boolean;
  auto_approve: boolean;
  yt_handle: string | null;
  yt_cookies: boolean;
  created_at: string;
  last_login_at: string | null;
  pending_requests: number;
  plex_email: string | null;
  /** Invited, hasn't signed in yet. */
  invited: boolean;
  invited_at: string | null;
}

export interface CustomRole {
  id: number;
  name: string;
  permissions: Perm[];
  /** How many people have it. */
  users: number;
}

export interface RolesState {
  catalog: { key: Perm; label: string; description: string }[];
  roles: CustomRole[];
}

export interface PlexFriend {
  id: number;
  username: string;
  email: string | null;
  thumb: string | null;
  status: "invited" | "joined" | null;
}

export interface Profile {
  id: number;
  name: string;
  role: "admin" | "user";
  role_id: number | null;
  role_name: string;
  permissions: Perm[];
  thumb: string | null;
  plex: boolean;
  auto_approve: boolean;
  yt_handle: string | null;
  yt_channel_id: string | null;
  /** Has a YTarr password (the local admin), rather than only signing in with Plex. */
  password: boolean;
  yt_cookies: boolean;
  yt_feed_ok_at: string | null;
  yt_feed_error: string | null;
  recs_refreshed_at: string | null;
  plex_history: boolean;
  extension: {
    paired: boolean;
    /** A copy was downloaded and hasn't connected yet. */
    pending: boolean;
    browser: string | null;
    paired_at: string | null;
    synced_at: string | null;
  };
}

export type RequestStatus = "pending" | "approved" | "declined" | "added";

export interface ChannelRequest {
  id: number;
  user_id: number;
  user: string | null;
  /** The channel's id, or the playlist's for a playlist request. */
  channel_id: string;
  kind: "channel" | "playlist" | "video";
  /** Set when the request is for one video rather than the whole channel. */
  video_id: string | null;
  video_title: string | null;
  name: string;
  handle: string | null;
  avatar_url: string | null;
  status: RequestStatus;
  note: string | null;
  created_at: string;
  decided_at: string | null;
  decided_by: string | null;
}

export interface RecVideo {
  id: string;
  title: string;
  thumb: string | null;
}

export interface Recommendation {
  id: number;
  channel_id: string;
  name: string;
  handle: string | null;
  thumb_url: string | null;
  score: number;
  reasons: string[];
  videos: RecVideo[];
  refreshed_at: string;
}

export interface UpNext {
  id: string;
  title: string;
  channel_id: string;
  channel_name: string;
  published_at: string | null;
  duration: number | null;
}

export interface Recommendations {
  channels: Recommendation[];
  /** Channels they subscribe to on YouTube that YTarr doesn't have yet. */
  subscriptions: Recommendation[];
  up_next: UpNext[];
  refreshed_at: string | null;
  refreshing: boolean;
  next_refresh_allowed: string | null;
  sources: {
    youtube_account: boolean;
    /** Why their YouTube account couldn't be read last time; older suggestions are kept. */
    youtube_error: string | null;
    youtube_handle: boolean;
    plex: boolean;
  };
}

export interface StatsDay {
  day: string;
  downloads: number;
  downloaded_bytes: number;
  cleaned: number;
  cleaned_bytes: number;
  failed: number;
  library_bytes: number | null;
  library_videos: number | null;
}

export interface StatsOverview {
  days: number;
  plex: boolean;
  totals: {
    channels: number;
    paused_channels: number;
    videos: number;
    bytes: number;
    free_bytes: number | null;
    watched: number;
    /** Videos whose watching counts: what `watched` is out of. */
    tracked: number;
    hours: number;
    shorts: number;
    lives: number;
    queued: number;
    failed: number;
    skipped: number;
    deleted: number;
    freed_bytes: number;
  };
  series: StatsDay[];
  top_channels: { id: string; name: string; videos: number; bytes: number; watched: number | null }[];
}

export interface ChannelStats {
  downloaded: number;
  bytes: number;
  /** Null when the channel ignores watching. */
  watched: number | null;
  avg_duration: number | null;
  known: number;
  queued: number;
  skipped: number;
  failed: number;
  deleted: number;
  freed_bytes: number;
  days_between_uploads: number | null;
  uploads_per_month: { month: string; uploads: number }[];
  plex: boolean;
}

export interface Notifier {
  id: number;
  name: string;
  service: string | null;
  url: string | null;
  events: string[];
  enabled: boolean;
  last_sent_at: string | null;
  last_error: string | null;
}

export interface NotifierList {
  notifiers: Notifier[];
  events: { id: string; label: string }[];
  defaults: string[];
}
