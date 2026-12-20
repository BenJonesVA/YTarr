import { Avatar, Group, Skeleton, Stack } from "@mantine/core";
import type { ReactNode } from "react";
import { Link } from "react-router";
import type { Video } from "../api";
import { ago, duration } from "../format";
import classes from "./VideoCard.module.css";

export type CardVideo = Pick<
  Video,
  | "id"
  | "title"
  | "channel_id"
  | "duration"
  | "kind"
  | "published_at"
  | "plex_views"
  | "view_offset"
  | "height"
> & { channel_name?: string | null; is_new?: boolean };

const KIND_LABEL: Partial<Record<Video["kind"], string>> = { short: "Short", live: "Live" };

export function thumbUrl(id: string) {
  return `/api/videos/${id}/thumb`;
}

export function channelAvatarUrl(id: string) {
  return `/api/channels/${id}/avatar`;
}

/** How far through the owner is, 0–100, or null when not started. */
export function watchedPct(v: CardVideo): number | null {
  if (!v.view_offset || !v.duration) return null;
  return Math.min(100, Math.round((v.view_offset / v.duration) * 100));
}

export function timeLeft(v: CardVideo): string {
  if (!v.view_offset || !v.duration) return "";
  const left = Math.max(v.duration - v.view_offset, 0);
  return left < 60 ? "Under a minute left" : `${Math.round(left / 60)} min left`;
}

export function resolution(h: number | null | undefined): string {
  if (!h) return "";
  return h >= 2160 ? "4K" : h >= 1440 ? "1440p" : `${h}p`;
}

/** A 16:9 thumbnail card that opens the video's watch page. */
export function VideoCard({
  video: v,
  meta,
  badge,
  dim,
  footer,
}: {
  video: CardVideo;
  /** The line under the channel name; defaults to age and resolution. */
  meta?: ReactNode;
  /** A tag on the top-left corner, e.g. "Leaving in 2 days". Defaults to NEW for new videos. */
  badge?: ReactNode;
  dim?: boolean;
  footer?: ReactNode;
}) {
  const pct = watchedPct(v);
  const kind = KIND_LABEL[v.kind];
  const defaultMeta = [ago(v.published_at), resolution(v.height)].filter(Boolean).join(" · ");
  return (
    <Stack gap={12} miw={0}>
      <Link
        to={`/watch/${v.id}`}
        className={classes.card}
        aria-label={`${v.title}${v.channel_name ? `, ${v.channel_name}` : ""}`}
      >
        <div className={`${classes.thumb} ${dim ? classes.dim : ""}`}>
          <img src={thumbUrl(v.id)} alt="" loading="lazy" />
          {v.duration ? <span className={classes.duration}>{duration(v.duration)}</span> : null}
          {badge ??
            (v.is_new && (
              <span
                className={classes.topLeft}
                style={{ background: "var(--mantine-color-coral-5)", color: "#fff" }}
              >
                NEW
              </span>
            ))}
          {kind && <span className={classes.topRight}>{kind}</span>}
          {pct != null ? (
            <div className={classes.bar}>
              <div style={{ width: `${pct}%` }} />
            </div>
          ) : v.plex_views ? (
            <div className={classes.bar} title="Watched">
              <div style={{ width: "100%" }} />
            </div>
          ) : null}
        </div>
        <Group gap={12} wrap="nowrap" align="flex-start">
          <Avatar
            src={channelAvatarUrl(v.channel_id)}
            name={v.channel_name ?? undefined}
            color="initials"
            size={36}
            alt=""
          />
          <div style={{ minWidth: 0 }}>
            <div className={classes.title}>{v.title}</div>
            {v.channel_name && (
              <div className={classes.meta} style={{ marginTop: 4 }}>
                {v.channel_name}
              </div>
            )}
            <div className={classes.meta}>{meta ?? defaultMeta}</div>
          </div>
        </Group>
      </Link>
      {footer}
    </Stack>
  );
}

export function VideoGrid({ children }: { children: ReactNode }) {
  return <div className={classes.grid}>{children}</div>;
}

export function VideoGridSkeleton({ count = 8 }: { count?: number }) {
  return (
    <VideoGrid>
      {Array.from({ length: count }, (_, i) => (
        <Stack key={i} gap={12}>
          <Skeleton radius={12} style={{ aspectRatio: "16 / 9" }} />
          <Group gap={12} wrap="nowrap">
            <Skeleton circle height={36} />
            <Stack gap={6} style={{ flex: 1 }}>
              <Skeleton height={12} />
              <Skeleton height={10} width="60%" />
            </Stack>
          </Group>
        </Stack>
      ))}
    </VideoGrid>
  );
}

export const tagClass = classes.topLeft;
