import {
  Alert,
  Button,
  Group,
  Modal,
  SegmentedControl,
  Stack,
  TextInput,
  Textarea,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { post, type ChannelRequest } from "../api";

export type RequestKind = "channel" | "playlist" | "video";

const TITLE: Record<RequestKind, string> = {
  channel: "a channel",
  playlist: "a playlist",
  video: "a video",
};

export const requestOutcome: Record<ChannelRequest["status"], string> = {
  pending: "Requested: an admin will review it",
  approved: "Added: downloads start shortly",
  added: "YTarr already has this channel",
  declined: "Declined",
};

const outcomes: Record<RequestKind, Record<ChannelRequest["status"], string>> = {
  channel: requestOutcome,
  playlist: { ...requestOutcome, added: "YTarr already follows this playlist" },
  video: {
    ...requestOutcome,
    approved: "Queued: it downloads shortly",
    added: "YTarr already has this video",
  },
};

/** What a request is for: one video's title, or the channel's name. */
export function requestLabel(r: ChannelRequest) {
  return r.video_id ? (r.video_title ?? r.video_id) : r.name;
}

/** Ask for a channel (any URL or @handle), a playlist or one video (their links). Admins and auto-approved
 * users get it added at once. */
export function useRequest() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { channel?: string; playlist?: string; video?: string; note?: string }) =>
      post<ChannelRequest>("/api/requests", body),
    onSuccess: (r) => {
      notifications.show({
        color: r.status === "pending" ? "blue" : "teal",
        title: requestLabel(r),
        message: outcomes[r.kind][r.status],
      });
      qc.invalidateQueries({ queryKey: ["requests"] });
      qc.invalidateQueries({ queryKey: ["recommendations"] });
      qc.invalidateQueries({ queryKey: ["channels"] });
      if (r.video_id) {
        for (const key of ["videos", "queue", "overview"]) {
          qc.invalidateQueries({ queryKey: [key] });
        }
      }
    },
  });
}

export function RequestChannelModal({
  opened,
  onClose,
  kind: initial = "channel",
}: {
  opened: boolean;
  onClose: () => void;
  kind?: RequestKind;
}) {
  const [kind, setKind] = useState<RequestKind>(initial);
  const [target, setTarget] = useState("");
  const [note, setNote] = useState("");
  const request = useRequest();
  useEffect(() => {
    if (opened) setKind(initial);
  }, [opened, initial]);
  const close = () => {
    request.reset();
    setTarget("");
    setNote("");
    onClose();
  };
  const video = kind === "video";
  return (
    <Modal opened={opened} onClose={close} title={`Request ${TITLE[kind]}`}>
      <Stack
        component="form"
        onSubmit={(e) => {
          e.preventDefault();
          request.mutate({ [kind]: target, note: note || undefined }, { onSuccess: close });
        }}
      >
        <SegmentedControl
          fullWidth
          value={kind}
          onChange={(v) => {
            setKind(v as RequestKind);
            request.reset();
          }}
          data={[
            { value: "channel", label: "A channel" },
            { value: "playlist", label: "A playlist" },
            { value: "video", label: "One video" },
          ]}
        />
        {request.error && <Alert color="red">{(request.error as Error).message}</Alert>}
        {kind === "playlist" ? (
          <TextInput
            key="playlist"
            label="Playlist link"
            description="It becomes its own show, and new additions to it download too"
            placeholder="https://www.youtube.com/playlist?list=…"
            value={target}
            onChange={(e) => setTarget(e.currentTarget.value)}
            required
            data-autofocus
          />
        ) : video ? (
          <TextInput
            key="video"
            label="Video link"
            description="Just this video is downloaded, not the rest of its channel"
            placeholder="https://www.youtube.com/watch?v=… or https://youtu.be/…"
            value={target}
            onChange={(e) => setTarget(e.currentTarget.value)}
            required
            data-autofocus
          />
        ) : (
          <TextInput
            key="channel"
            label="Channel"
            description="A channel link, an @handle, or a link to one of its videos"
            placeholder="@BlenderOfficial"
            value={target}
            onChange={(e) => setTarget(e.currentTarget.value)}
            required
            data-autofocus
          />
        )}
        <Textarea
          label="Note for the admin"
          placeholder="Optional"
          maxLength={500}
          value={note}
          onChange={(e) => setNote(e.currentTarget.value)}
        />
        <Group justify="flex-end">
          <Button variant="default" onClick={close}>
            Cancel
          </Button>
          <Button type="submit" loading={request.isPending}>
            Request
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
