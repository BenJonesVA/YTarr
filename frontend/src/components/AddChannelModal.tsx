import { Alert, Button, Group, Modal, Stack, TextInput } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { post, type Channel } from "../api";
import { BackfillPicker, backfillValue, type Backfill } from "./BackfillPicker";

export function AddChannelModal({ opened, onClose }: { opened: boolean; onClose: () => void }) {
  const qc = useQueryClient();
  const [url, setUrl] = useState("");
  const [backfill, setBackfill] = useState<Backfill>({ mode: "last_n", count: 5, since: "" });

  const add = useMutation({
    mutationFn: () =>
      post<Channel>("/api/channels", {
        url,
        backfill_mode: backfill.mode,
        backfill_value: backfillValue(backfill),
      }),
    onSuccess: (ch) => {
      notifications.show({
        color: "teal",
        title: `Subscribed to ${ch.name}`,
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
    <Modal opened={opened} onClose={onClose} title="Add channel" size="lg">
      <form onSubmit={submit}>
        <Stack>
          <TextInput
            label="Channel"
            placeholder="https://www.youtube.com/@handle, a channel URL, or any video URL"
            value={url}
            onChange={(e) => setUrl(e.currentTarget.value)}
            required
            data-autofocus
          />
          <BackfillPicker value={backfill} onChange={setBackfill} />
          {add.error && <Alert color="red">{(add.error as Error).message}</Alert>}
          <Group justify="flex-end">
            <Button variant="default" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" loading={add.isPending}>
              Subscribe
            </Button>
          </Group>
        </Stack>
      </form>
    </Modal>
  );
}
