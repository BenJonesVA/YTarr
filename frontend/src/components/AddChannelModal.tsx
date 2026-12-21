import { Alert, Button, Group, Modal, SegmentedControl, Stack, TextInput } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { post, type Channel, type SourceKind } from "../api";
import { BackfillPicker, backfillValue, type Backfill } from "./BackfillPicker";

export function AddChannelModal({ opened, onClose }: { opened: boolean; onClose: () => void }) {
  const qc = useQueryClient();
  const [kind, setKind] = useState<SourceKind>("channel");
  const [url, setUrl] = useState("");
  const [backfill, setBackfill] = useState<Backfill>({ mode: "last_n", count: 5, since: "" });
  const playlist = kind === "playlist";

  const add = useMutation({
    mutationFn: () =>
      post<Channel>("/api/channels", {
        url,
        kind,
        backfill_mode: backfill.mode,
        backfill_value: backfillValue(backfill),
      }),
    onSuccess: (ch) => {
      notifications.show({
        color: "teal",
        title: ch.kind === "playlist" ? `Following ${ch.name}` : `Subscribed to ${ch.name}`,
        message: "Fetching its video list in the background.",
      });
      qc.invalidateQueries({ queryKey: ["channels"] });
      setUrl("");
      onClose();
    },
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    add.mutate();
  };

  return (
    <Modal
      opened={opened}
      onClose={onClose}
      title={playlist ? "Follow a playlist" : "Add channel"}
      size="lg"
    >
      <form onSubmit={submit}>
        <Stack>
          <SegmentedControl
            fullWidth
            value={kind}
            onChange={(v) => {
              setKind(v as SourceKind);
              add.reset();
            }}
            data={[
              { value: "channel", label: "Channel" },
              { value: "playlist", label: "Playlist" },
            ]}
          />
          {playlist ? (
            <TextInput
              key="playlist"
              label="Playlist"
              description="It becomes its own show in Plex, whoever uploaded the videos"
              placeholder="https://www.youtube.com/playlist?list=…"
              value={url}
              onChange={(e) => setUrl(e.currentTarget.value)}
              required
              data-autofocus
            />
          ) : (
            <TextInput
              key="channel"
              label="Channel"
              placeholder="https://www.youtube.com/@handle, a channel URL, or any video URL"
              value={url}
              onChange={(e) => setUrl(e.currentTarget.value)}
              required
              data-autofocus
            />
          )}
          <BackfillPicker value={backfill} onChange={setBackfill} playlist={playlist} />
          {add.error && <Alert color="red">{(add.error as Error).message}</Alert>}
          <Group justify="flex-end">
            <Button variant="default" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" loading={add.isPending}>
              {playlist ? "Follow" : "Subscribe"}
            </Button>
          </Group>
        </Stack>
      </form>
    </Modal>
  );
}
