import {
  Alert,
  Anchor,
  Avatar,
  Badge,
  Box,
  Button,
  Center,
  Group,
  Loader,
  Spoiler,
  Stack,
  Text,
  Title,
} from "@mantine/core";
import {
  IconAlertTriangle,
  IconBrandYoutube,
  IconDownload,
  IconPin,
  IconPinnedOff,
  IconTrash,
  IconViewportNarrow,
  IconViewportWide,
} from "@tabler/icons-react";
import { useHotkeys, useLocalStorage } from "@mantine/hooks";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import dayjs from "dayjs";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { api, type VideoDetail } from "../api";
import { can, useMe } from "../auth";
import { ConfirmDelete, useVideoAction } from "../components/VideoActions";
import { channelAvatarUrl, resolution, thumbUrl } from "../components/VideoCard";
import { duration } from "../format";
import { surfaces } from "../theme";
import { useFeed } from "./OverviewPage";
import classes from "./WatchPage.module.css";

const REPORT_EVERY = 15; // seconds of playback between progress reports
const RESUME_SLACK = 10; // don't resume in the last few seconds

function useProgressReporter(id: string, enabled: boolean) {
  const qc = useQueryClient();
  const last = useRef(0);
  const send = useCallback(
    (position: number, length: number | null, final = false) => {
      if (!enabled || !Number.isFinite(position)) return;
      last.current = position;
      void fetch(`/api/videos/${id}/progress`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "same-origin",
        keepalive: true, // still sent when the page is closing
        body: JSON.stringify({
          position: Math.floor(position),
          duration: length && Number.isFinite(length) ? Math.floor(length) : null,
        }),
      }).then(() => {
        if (final) qc.invalidateQueries({ queryKey: ["videos"] });
      });
    },
    [id, enabled, qc],
  );
  const tick = useCallback(
    (position: number, length: number | null) => {
      if (Math.abs(position - last.current) >= REPORT_EVERY) send(position, length);
    },
    [send],
  );
  return { send, tick };
}

function Player({ v, admin }: { v: VideoDetail; admin: boolean }) {
  const ref = useRef<HTMLVideoElement>(null);
  const [params] = useSearchParams();
  const [failed, setFailed] = useState(false);
  const { send, tick } = useProgressReporter(v.id, admin);

  // Report where we got to when leaving the page.
  useEffect(() => {
    const el = ref.current;
    return () => {
      if (el && el.currentTime > 0 && !el.ended) send(el.currentTime, el.duration, true);
    };
  }, [send]);

  const onLoaded = () => {
    const el = ref.current;
    if (!el) return;
    const t = Number(params.get("t")) || (admin ? (v.view_offset ?? 0) : 0);
    if (t > 0 && t < el.duration - RESUME_SLACK) el.currentTime = t;
  };

  if (failed) {
    return (
      <Box className={classes.video}>
        <Center h="100%" p="lg">
          <Alert
            icon={<IconAlertTriangle />}
            color="orange"
            title="This browser can't play the file"
            maw={520}
          >
            The video is stored in a format this browser doesn't support (often MKV, or AV1 on
            Safari). Watch it in Plex, download the file, or set the container to MP4 for future
            downloads.
          </Alert>
        </Center>
      </Box>
    );
  }
  return (
    <video
      ref={ref}
      key={v.id}
      src={`/api/videos/${v.id}/stream`}
      poster={thumbUrl(v.id)}
      controls
      autoPlay
      playsInline
      preload="metadata"
      onLoadedMetadata={onLoaded}
      onTimeUpdate={(e) => tick(e.currentTarget.currentTime, e.currentTarget.duration)}
      onPause={(e) =>
        !e.currentTarget.ended && send(e.currentTarget.currentTime, e.currentTarget.duration)
      }
      onEnded={(e) => send(e.currentTarget.duration, e.currentTarget.duration, true)}
      onError={() => setFailed(true)}
      className={classes.video}
    >
      {v.subtitles.map((lang) => (
        <track
          key={lang}
          kind="subtitles"
          srcLang={lang}
          label={lang}
          src={`/api/videos/${v.id}/subtitles/${lang}.vtt`}
        />
      ))}
    </video>
  );
}

function MoreFrom({ v }: { v: VideoDetail }) {
  const more = useFeed({ channel_id: v.channel_id, limit: 9 });
  const items = (more.data?.items ?? []).filter((x) => x.id !== v.id).slice(0, 8);
  if (!items.length) return null;
  return (
    <Stack gap={12}>
      <Text fw={700} fz={16}>
        More from {v.channel_name}
      </Text>
      {items.map((x) => (
        <Group
          key={x.id}
          renderRoot={(props) => <Link to={`/watch/${x.id}`} {...props} />}
          gap={12}
          wrap="nowrap"
          align="flex-start"
          style={{ color: "inherit", textDecoration: "none" }}
        >
          <Box
            w={160}
            pos="relative"
            style={{ flex: "none", aspectRatio: "16 / 9", borderRadius: 8, overflow: "hidden" }}
            bg={surfaces.raised}
          >
            <img
              src={thumbUrl(x.id)}
              alt=""
              loading="lazy"
              style={{ width: "100%", height: "100%", objectFit: "cover" }}
            />
            {x.duration ? (
              <Text
                span
                pos="absolute"
                right={6}
                bottom={6}
                fz={11}
                fw={700}
                px={5}
                c="white"
                style={{ background: "rgba(0,0,0,0.8)", borderRadius: 4 }}
              >
                {duration(x.duration)}
              </Text>
            ) : null}
          </Box>
          <div style={{ minWidth: 0 }}>
            <Text fz={14} fw={600} lineClamp={2} lh={1.35}>
              {x.title}
            </Text>
            <Text fz={12} c="dimmed" mt={4}>
              {dayjs(x.published_at).fromNow()}
              {x.plex_views ? " · Watched" : ""}
            </Text>
          </div>
        </Group>
      ))}
    </Stack>
  );
}

export function WatchPage() {
  const { id = "" } = useParams();
  const me = useMe();
  const admin = me.role === "admin"; // only the Plex owner's place and plays are kept
  const mayKeep = can(me, "videos") || can(me, "cleanup");
  const action = useVideoAction();
  const detail = useQuery({
    queryKey: ["videos", "detail", id],
    queryFn: () => api<VideoDetail>(`/api/videos/${id}`),
    // The player owns its position; don't reload it while watching.
    refetchOnWindowFocus: false,
  });
  const v = detail.data;
  const [theater, setTheater] = useLocalStorage({ key: "ytarr-theater", defaultValue: false });
  const toggleTheater = () => setTheater((t) => !t);
  const [confirmDelete, setConfirmDelete] = useState(false);
  useHotkeys([["t", toggleTheater]]);
  useEffect(() => {
    if (v) document.title = `${v.title} · YTarr`;
    return () => {
      document.title = "YTarr";
    };
  }, [v]);

  if (detail.isPending) {
    return (
      <Center py={80}>
        <Loader />
      </Center>
    );
  }
  if (!v) {
    return <Alert color="red">{detail.error?.message ?? "Video not found"}</Alert>;
  }

  return (
    <div className={classes.page} data-theater={theater || undefined}>
      <div className={classes.player}>
        {v.playable ? (
          <Player v={v} admin={admin} />
        ) : (
          <Box className={classes.video} pos="relative">
            <img
              src={thumbUrl(v.id)}
              alt=""
              style={{ width: "100%", height: "100%", objectFit: "cover", opacity: 0.35 }}
            />
            <Center pos="absolute" inset={0}>
              <Text fw={600}>This video isn't downloaded ({v.status}).</Text>
            </Center>
          </Box>
        )}
      </div>
      <Stack gap={18} className={classes.info}>
        <Title order={1} fz={22} fw={700} lh={1.3}>
          {v.title}
        </Title>
        <Group justify="space-between" gap="md">
          <Group
            gap={12}
            renderRoot={(props) => <Link to={`/channels/${v.channel_id}`} {...props} />}
            style={{ color: "inherit", textDecoration: "none" }}
          >
            <Avatar
              src={v.channel_has_avatar ? channelAvatarUrl(v.channel_id) : null}
              name={v.channel_name ?? undefined}
              color="initials"
              size={40}
              alt=""
            />
            <div>
              <Text fw={600}>{v.channel_name}</Text>
              {v.channel_handle && (
                <Text fz={13} c="dimmed">
                  {v.channel_handle}
                </Text>
              )}
            </div>
          </Group>
          <Group gap={8}>
            {v.playable && (
              <Button
                variant="default"
                radius="xl"
                visibleFrom="lg"
                title="Theater mode (t)"
                leftSection={
                  theater ? <IconViewportNarrow size={16} /> : <IconViewportWide size={16} />
                }
                onClick={toggleTheater}
              >
                {theater ? "Default view" : "Theater"}
              </Button>
            )}
            {mayKeep && v.status === "downloaded" && (
              <Button
                variant="default"
                radius="xl"
                leftSection={v.pinned ? <IconPinnedOff size={16} /> : <IconPin size={16} />}
                loading={action.isPending}
                onClick={() => action.mutate({ ids: [v.id], action: v.pinned ? "unpin" : "pin" })}
              >
                {v.pinned ? "Stop keeping" : "Keep"}
              </Button>
            )}
            {mayKeep && v.status === "downloaded" && (
              <Button
                variant="default"
                radius="xl"
                color="red"
                leftSection={<IconTrash size={16} />}
                onClick={() => setConfirmDelete(true)}
              >
                Delete
              </Button>
            )}
            {v.playable && (
              <Button
                variant="default"
                radius="xl"
                component="a"
                href={`/api/videos/${v.id}/stream`}
                download
                leftSection={<IconDownload size={16} />}
              >
                Download
              </Button>
            )}
            <Button
              variant="default"
              radius="xl"
              component="a"
              href={`https://www.youtube.com/watch?v=${v.id}`}
              target="_blank"
              rel="noreferrer"
              leftSection={<IconBrandYoutube size={16} />}
            >
              YouTube
            </Button>
          </Group>
        </Group>
        <ConfirmDelete
          count={1}
          size={v.size_bytes ?? 0}
          opened={confirmDelete}
          onClose={() => setConfirmDelete(false)}
          onConfirm={() => {
            setConfirmDelete(false);
            action.mutate({ ids: [v.id], action: "delete" });
          }}
        />
        <Box
          p={16}
          bg={surfaces.card}
          style={{ borderRadius: 12, border: `1px solid ${surfaces.border}` }}
        >
          <Group gap={8} mb={v.description ? 10 : 0}>
            <Text fz={14} fw={600}>
              {v.published_at ? dayjs(v.published_at).format("D MMMM YYYY") : "Date unknown"}
            </Text>
            {v.height && (
              <Badge variant="light" color="gray">
                {resolution(v.height)}
              </Badge>
            )}
            {v.kind !== "video" && (
              <Badge variant="light" color="grape">
                {v.kind}
              </Badge>
            )}
            {v.plex_views ? (
              <Badge variant="light" color="teal">
                Watched
              </Badge>
            ) : null}
            {v.pinned && (
              <Badge variant="light" color="blue">
                Kept
              </Badge>
            )}
            {v.leaving_at && (
              <Badge variant="light" color="yellow">
                Leaving {dayjs(v.leaving_at).fromNow()}
              </Badge>
            )}
          </Group>
          {v.description && (
            <Spoiler maxHeight={72} showLabel="Show more" hideLabel="Show less">
              <Text fz={14} c="dark.1" style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
                {v.description}
              </Text>
            </Spoiler>
          )}
        </Box>
        {!admin && (
          <Text fz={12} c="dimmed">
            Watching here doesn't change what Plex shows as watched.{" "}
            <Anchor component={Link} to="/for-you" fz={12}>
              Back to For you
            </Anchor>
          </Text>
        )}
      </Stack>
      <div className={classes.side}>
        <MoreFrom v={v} />
      </div>
    </div>
  );
}
