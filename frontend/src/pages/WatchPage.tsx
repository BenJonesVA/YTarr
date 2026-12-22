import {
  ActionIcon,
  Alert,
  Anchor,
  Avatar,
  Badge,
  Box,
  Button,
  Center,
  Group,
  Loader,
  Select,
  Slider,
  Spoiler,
  Stack,
  Text,
  Title,
  Tooltip,
} from "@mantine/core";
import {
  IconAlertTriangle,
  IconBrandYoutube,
  IconCast,
  IconCastOff,
  IconDownload,
  IconPin,
  IconPinnedOff,
  IconPlayerPauseFilled,
  IconPlayerPlayFilled,
  IconTrash,
  IconViewportNarrow,
  IconViewportWide,
} from "@tabler/icons-react";
import { useHotkeys, useLocalStorage } from "@mantine/hooks";
import { notifications } from "@mantine/notifications";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import dayjs from "dayjs";
import { type RefObject, useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { api, type CastLink, post, type VideoDetail } from "../api";
import { can, useMe } from "../auth";
import {
  type CastState,
  castPlayOrPause,
  castSeek,
  castSubtitles,
  castVideo,
  stopCasting,
  useCast,
} from "../cast";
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

const clock = (s: number) => duration(s) || "0:00";

/** Stands in for the player while the video is on the TV. */
function CastPanel({ v, c }: { v: VideoDetail; c: CastState }) {
  const [drag, setDrag] = useState<number | null>(null);
  const [subtitle, setSubtitle] = useState<string | null>("off");
  const ready = c.duration > 0;
  return (
    <Box className={classes.video} pos="relative">
      <img
        src={thumbUrl(v.id)}
        alt=""
        style={{ width: "100%", height: "100%", objectFit: "cover", opacity: 0.3 }}
      />
      <Stack pos="absolute" inset={0} justify="center" align="center" gap="lg" p="lg">
        <Group gap={8}>
          <IconCast size={22} />
          <Text fw={600} fz={18}>
            Playing on {c.device ?? "your TV"}
          </Text>
          {(!ready || c.playerState === "BUFFERING") && <Loader size="xs" />}
        </Group>
        <Group gap="sm" w="100%" maw={680} wrap="nowrap">
          <ActionIcon
            size={44}
            radius="xl"
            variant="white"
            color="dark"
            disabled={!ready}
            onClick={castPlayOrPause}
            aria-label={c.paused ? "Play" : "Pause"}
          >
            {c.paused ? <IconPlayerPlayFilled size={20} /> : <IconPlayerPauseFilled size={20} />}
          </ActionIcon>
          <Text fz={13} w={56} ta="right" style={{ fontVariantNumeric: "tabular-nums" }}>
            {clock(drag ?? c.time)}
          </Text>
          <Slider
            style={{ flex: 1 }}
            min={0}
            max={c.duration || 1}
            step={1}
            value={Math.min(drag ?? c.time, c.duration || 1)}
            onChange={setDrag}
            onChangeEnd={(t) => {
              castSeek(t);
              setDrag(null);
            }}
            label={clock}
            disabled={!ready}
            aria-label="Position"
          />
          <Text fz={13} w={56} style={{ fontVariantNumeric: "tabular-nums" }}>
            {clock(c.duration)}
          </Text>
        </Group>
        {v.subtitles.length > 0 && (
          <Select
            size="xs"
            w={160}
            aria-label="Subtitles"
            value={subtitle}
            allowDeselect={false}
            data={[
              { value: "off", label: "Subtitles off" },
              ...v.subtitles.map((lang) => ({ value: lang, label: `Subtitles: ${lang}` })),
            ]}
            onChange={(lang) => {
              setSubtitle(lang);
              castSubtitles(!lang || lang === "off" ? null : v.subtitles.indexOf(lang));
            }}
          />
        )}
      </Stack>
    </Box>
  );
}

function Player({
  v,
  admin,
  videoRef: ref,
}: {
  v: VideoDetail;
  admin: boolean;
  videoRef: RefObject<HTMLVideoElement | null>;
}) {
  const [params] = useSearchParams();
  const [failed, setFailed] = useState(false);
  const { send, tick } = useProgressReporter(v.id, admin);
  const c = useCast();
  const casting = c.videoId === v.id;
  const live = useRef<HTMLVideoElement | null>(null); // the element, even after React lets go
  const resumeAt = useRef<number | null>(null); // where the TV stopped

  // Report where we got to when leaving the page.
  useEffect(
    () => () => {
      const el = live.current;
      if (el && el.currentTime > 0 && !el.ended) send(el.currentTime, el.duration, true);
    },
    [send],
  );

  // While the TV plays this video, report its progress as the local player would.
  const remote = useRef({ time: 0, duration: 0 });
  useEffect(() => {
    if (!casting) return;
    if (c.time > 0) remote.current = { time: c.time, duration: c.duration };
    if (c.playerState === "PLAYING") tick(c.time, c.duration || null);
  }, [casting, c.time, c.duration, c.playerState, tick]);
  useEffect(() => {
    if (casting && c.paused && c.time > 0) send(c.time, c.duration || null);
  }, [casting, c.paused, c.time, c.duration, send]);
  // When casting stops (or the page closes), record the TV's place and carry on from it here.
  useEffect(() => {
    if (!casting) return;
    live.current = null; // the local element is gone
    return () => {
      const { time, duration: length } = remote.current;
      remote.current = { time: 0, duration: 0 };
      if (time <= 0) return;
      if (length && time >= length - RESUME_SLACK) send(length, length, true);
      else {
        send(time, length || null, true);
        resumeAt.current = time;
      }
    };
  }, [casting, send]);

  const onLoaded = () => {
    const el = ref.current;
    if (!el) return;
    live.current = el;
    const fromTv = resumeAt.current;
    resumeAt.current = null;
    const t = fromTv ?? (Number(params.get("t")) || (admin ? (v.view_offset ?? 0) : 0));
    if (t > 0 && t < el.duration - RESUME_SLACK) el.currentTime = t;
    if (fromTv !== null) el.pause(); // back from the TV: wait to be told to play
  };

  if (casting) return <CastPanel v={v} c={c} />;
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
  const videoRef = useRef<HTMLVideoElement>(null);
  const cast = useCast();
  const [castBusy, setCastBusy] = useState(false);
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

  const casting = cast.videoId === v.id;
  const castable = v.container === "mp4" || v.container === "webm";
  const startCast = async () => {
    setCastBusy(true);
    try {
      await castVideo({
        id: v.id,
        title: v.title,
        channel: v.channel_name,
        startAt: () => videoRef.current?.currentTime ?? 0,
        link: async () => {
          const link = await post<CastLink>(`/api/videos/${v.id}/cast`);
          if (link.warning) notifications.show({ color: "yellow", message: link.warning });
          return link;
        },
      });
    } catch (e) {
      notifications.show({ color: "red", message: (e as Error).message });
    } finally {
      setCastBusy(false);
    }
  };

  return (
    <div className={classes.page} data-theater={theater || undefined}>
      <div className={classes.player}>
        {v.playable ? (
          <Player v={v} admin={admin} videoRef={videoRef} />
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
            {v.playable &&
              (casting ? (
                <Button
                  variant="default"
                  radius="xl"
                  leftSection={<IconCastOff size={16} />}
                  onClick={stopCasting}
                >
                  Stop casting
                </Button>
              ) : (
                cast.devices && (
                  <Tooltip label="Chromecast can't play MKV files" disabled={castable}>
                    <Button
                      variant="default"
                      radius="xl"
                      leftSection={<IconCast size={16} />}
                      loading={castBusy}
                      data-disabled={!castable || undefined}
                      onClick={(e) => (castable ? void startCast() : e.preventDefault())}
                    >
                      Cast
                    </Button>
                  </Tooltip>
                )
              ))}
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
