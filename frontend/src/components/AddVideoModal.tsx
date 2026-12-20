import { Alert, Anchor, Button, Group, Modal, Stack, Text, TextInput } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link } from "react-router";
import { post } from "../api";

interface Added {
  id: string;
  title: string;
  channel_id: string;
  channel_name: string;
  new_channel: boolean;
  followed: boolean;
}

/** Download one video by its link, for one-offs from channels you don't follow. */
export function AddVideoModal({ opened, onClose }: { opened: boolean; onClose: () => void }) {
  const qc = useQueryClient();
  const [url, setUrl] = useState("");

  const add = useMutation({
    mutationFn: () => post<Added>("/api/videos", { url }),
    onSuccess: (v) => {
      notifications.show({
        color: "teal",
        title: `Queued “${v.title}”`,
        message: v.new_channel
          ? `Added ${v.channel_name} for this video only. YTarr won't check it for new uploads unless you follow it.`
          : "It's at the front of the download queue.",
      });
      for (const key of ["channels", "videos", "queue", "overview"]) {
        qc.invalidateQueries({ queryKey: [key] });
      }
      setUrl("");
      onClose();
    },
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    add.mutate();
  };

  return (
    <Modal opened={opened} onClose={onClose} title="Add a video" size="lg">
      <form onSubmit={submit}>
        <Stack>
          <TextInput
            label="Video link"
            placeholder="https://www.youtube.com/watch?v=… or https://youtu.be/…"
            value={url}
            onChange={(e) => setUrl(e.currentTarget.value)}
            required
            data-autofocus
          />
          <Text size="sm" c="dimmed">
            Downloads just this video. If YTarr doesn't have its channel yet, the channel is added
            without following it, so nothing else from it is downloaded. To get every new upload,
            use{" "}
            <Anchor component={Link} to="/channels" onClick={onClose} size="sm">
              Add channel
            </Anchor>{" "}
            instead.
          </Text>
          {add.error && <Alert color="red">{(add.error as Error).message}</Alert>}
          <Group justify="flex-end">
            <Button variant="default" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" loading={add.isPending}>
              Download
            </Button>
          </Group>
        </Stack>
      </form>
    </Modal>
  );
}
