/**
 * Google Cast: send a video to a Chromecast or Google TV, and control it from the watch page.
 *
 * The sender SDK comes from Google at run time (there is no npm package), so only the few parts
 * used here are typed below. It works only in Chrome-based browsers and only on HTTPS (or
 * localhost); elsewhere the SDK is never loaded and `useCast().devices` stays false.
 */
import { useSyncExternalStore } from "react";
import type { CastLink } from "./api";

const SDK_URL = "https://www.gstatic.com/cv/js/sender/v1/cast_sender.js?loadCastFramework=1";
const SDK_TIMEOUT = 15_000;

/* ---- The parts of the Cast SDK this file uses ---- */

interface CastSession {
  getCastDevice(): { friendlyName: string };
  loadMedia(req: unknown): Promise<unknown>;
  getMediaSession(): {
    editTracksInfo(req: unknown, ok: () => void, err: (e: unknown) => void): void;
  } | null;
}
interface CastContext {
  setOptions(o: { receiverApplicationId: string; autoJoinPolicy: string }): void;
  getCastState(): string;
  getCurrentSession(): CastSession | null;
  requestSession(): Promise<unknown>;
  endCurrentSession(stopCasting: boolean): void;
  addEventListener(type: string, fn: () => void): void;
}
interface RemotePlayer {
  isConnected: boolean;
  isPaused: boolean;
  currentTime: number;
  duration: number;
  playerState: string | null;
  mediaInfo: { contentId: string } | null;
}
interface RemotePlayerController {
  addEventListener(type: string, fn: () => void): void;
  playOrPause(): void;
  seek(): void;
}
interface CastFramework {
  CastContext: { getInstance(): CastContext };
  CastContextEventType: { CAST_STATE_CHANGED: string };
  CastState: { NO_DEVICES_AVAILABLE: string };
  RemotePlayer: new () => RemotePlayer;
  RemotePlayerController: new (p: RemotePlayer) => RemotePlayerController;
  RemotePlayerEventType: { ANY_CHANGE: string };
}
type ChromeCast = {
  AutoJoinPolicy: { ORIGIN_SCOPED: string };
  Image: new (url: string) => unknown;
  media: {
    DEFAULT_MEDIA_RECEIVER_APP_ID: string;
    MediaInfo: new (contentId: string, contentType: string) => any;
    GenericMediaMetadata: new () => any;
    Track: new (id: number, type: string) => any;
    TrackType: { TEXT: string };
    TextTrackType: { SUBTITLES: string };
    LoadRequest: new (info: unknown) => any;
    EditTracksInfoRequest: new (activeTrackIds: number[]) => unknown;
  };
};

declare global {
  interface Window {
    __onGCastApiAvailable?: (available: boolean) => void;
    cast?: { framework: CastFramework };
    chrome?: { cast?: ChromeCast };
  }
}

/* ---- State, shared by every component that casts ---- */

export interface CastState {
  /** A Cast device is on the network and the SDK is ready. */
  devices: boolean;
  connected: boolean;
  device: string | null;
  /** The YTarr video id the TV is playing, if any. */
  videoId: string | null;
  time: number;
  duration: number;
  paused: boolean;
  /** PLAYING, PAUSED, BUFFERING or IDLE; null before anything is loaded. */
  playerState: string | null;
}

const IDLE: CastState = {
  devices: false,
  connected: false,
  device: null,
  videoId: null,
  time: 0,
  duration: 0,
  paused: false,
  playerState: null,
};

let state = IDLE;
const listeners = new Set<() => void>();
let ctx: CastContext | null = null;
let player: RemotePlayer | null = null;
let controller: RemotePlayerController | null = null;
let loading: Promise<boolean> | null = null;

function update() {
  if (!ctx || !player || !window.cast) return;
  const fw = window.cast.framework;
  state = {
    devices: ctx.getCastState() !== fw.CastState.NO_DEVICES_AVAILABLE,
    connected: player.isConnected,
    device: ctx.getCurrentSession()?.getCastDevice().friendlyName ?? null,
    videoId: player.isConnected ? (player.mediaInfo?.contentId ?? null) : null,
    time: player.currentTime || 0,
    duration: player.duration || 0,
    paused: player.isPaused,
    playerState: player.playerState,
  };
  listeners.forEach((fn) => fn());
}

function setUp(): void {
  const fw = window.cast!.framework;
  const cc = window.chrome!.cast!;
  ctx = fw.CastContext.getInstance();
  ctx.setOptions({
    receiverApplicationId: cc.media.DEFAULT_MEDIA_RECEIVER_APP_ID,
    autoJoinPolicy: cc.AutoJoinPolicy.ORIGIN_SCOPED, // rejoin a session after a page reload
  });
  player = new fw.RemotePlayer();
  controller = new fw.RemotePlayerController(player);
  controller.addEventListener(fw.RemotePlayerEventType.ANY_CHANGE, update);
  ctx.addEventListener(fw.CastContextEventType.CAST_STATE_CHANGED, update);
  update();
}

/** Loads the SDK once. Resolves false where casting can't work. */
function load(): Promise<boolean> {
  if (loading) return loading;
  loading = new Promise<boolean>((resolve) => {
    // Only Chrome-based browsers have Cast; don't fetch Google's script anywhere else.
    if (!window.isSecureContext || !("chrome" in window)) return resolve(false);
    const timer = window.setTimeout(() => resolve(false), SDK_TIMEOUT);
    window.__onGCastApiAvailable = (available) => {
      window.clearTimeout(timer);
      if (available && window.cast && window.chrome?.cast) {
        setUp();
        resolve(true);
      } else resolve(false);
    };
    const s = document.createElement("script");
    s.src = SDK_URL;
    s.async = true;
    s.onerror = () => {
      window.clearTimeout(timer);
      resolve(false);
    };
    document.head.append(s);
  });
  return loading;
}

function subscribe(fn: () => void) {
  void load();
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export function useCast(): CastState {
  return useSyncExternalStore(subscribe, () => state);
}

/* ---- Actions ---- */

export interface CastMedia {
  id: string;
  title: string;
  channel: string | null;
  /** Fetched after the device picker, so the picker opens while the click still counts. */
  link: () => Promise<CastLink>;
  startAt: () => number;
}

/**
 * Picks a TV if none is connected, then plays the video on it. Resolves false when the person
 * closes the device picker; rejects when the TV can't load the video.
 */
export async function castVideo(m: CastMedia): Promise<boolean> {
  if (!ctx || !window.chrome?.cast) throw new Error("Casting isn't available in this browser");
  const media = window.chrome.cast.media;
  if (!ctx.getCurrentSession()) {
    try {
      await ctx.requestSession();
    } catch (e) {
      if (e === "cancel") return false;
      throw new Error(`Couldn't connect to the TV (${String(e)})`);
    }
  }
  const session = ctx.getCurrentSession();
  if (!session) return false;
  const link = await m.link();

  // The TV opens these links itself, so they need the site's full address.
  const abs = (path: string) => new URL(path, window.location.origin).href;
  const info = new media.MediaInfo(m.id, link.content_type);
  info.contentUrl = abs(link.stream_url);
  const meta = new media.GenericMediaMetadata();
  meta.title = m.title;
  if (m.channel) meta.subtitle = m.channel;
  meta.images = [new window.chrome.cast.Image(abs(link.thumb_url))];
  info.metadata = meta;
  info.tracks = link.subtitles.map((sub, i) => {
    const t = new media.Track(i + 1, media.TrackType.TEXT);
    t.trackContentId = abs(sub.url);
    t.trackContentType = "text/vtt";
    t.subtype = media.TextTrackType.SUBTITLES;
    t.name = sub.lang;
    t.language = sub.lang;
    return t;
  });
  const req = new media.LoadRequest(info);
  req.currentTime = m.startAt();
  req.autoplay = true;
  try {
    await session.loadMedia(req);
  } catch (e) {
    throw new Error(`The TV couldn't play this video (${String(e)})`);
  }
  return true;
}

export function castPlayOrPause() {
  controller?.playOrPause();
}

export function castSeek(seconds: number) {
  if (!player || !controller) return;
  player.currentTime = seconds;
  controller.seek();
}

/** Subtitle track by its position in the CastLink's list; null turns subtitles off. */
export function castSubtitles(index: number | null) {
  const ms = ctx?.getCurrentSession()?.getMediaSession();
  const media = window.chrome?.cast?.media;
  if (!ms || !media) return;
  const req = new media.EditTracksInfoRequest(index === null ? [] : [index + 1]);
  ms.editTracksInfo(
    req,
    () => undefined,
    () => undefined,
  );
}

export function stopCasting() {
  ctx?.endCurrentSession(true);
}
