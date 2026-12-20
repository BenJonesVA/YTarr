import {
  Alert,
  Button,
  Group,
  Modal,
  NumberInput,
  SegmentedControl,
  Stack,
  Text,
  TextInput,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { post, type BackfillMode, type Channel } from "../api";

const BACKFILL_HELP: Record<BackfillMode, string> = {
  none: "Only download videos uploaded from now on.",
  last_n: "Also download this many of the channel's most recent existing videos.",
  since: "Also download existing videos uploaded on or after this date.",
  all: "Download the channel's entire back catalogue. Can be a lot of disk space.",
};

export function AddChannelModal({ opened, onClose }: { opened: boolean; onClose: () => void }) {
  const qc = useQueryClient();
  const [url, setUrl] = useState("");
  const [mode, setMode] = useState<BackfillMode>("last_n");
  const [count, setCount] = useState<number | string>(5);
  const [since, setSince] = useState("");

  const add = useMutation({
    mutationFn: () =>
      post<Channel>("/api/channels", {
        url,
        backfill_mode: mode,
        backfill_value: mode === "last_n" ? String(count) : mode === "since" ? since : null,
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
          <div>
            <Text size="sm" fw={500} mb={4}>
              Existing videos
            </Text>
            <SegmentedControl
              fullWidth
              value={mode}
              onChange={(v) => setMode(v as BackfillMode)}
              data={[
                { value: "none", label: "None" },
                { value: "last_n", label: "Latest N" },
                { value: "since", label: "Since date" },
                { value: "all", label: "All" },
              ]}
            />
            <Text size="xs" c="dimmed" mt={6}>
              {BACKFILL_HELP[mode]}
            </Text>
          </div>
          {mode === "last_n" && (
            <NumberInput label="How many" min={1} max={5000} value={count} onChange={setCount} />
          )}
          {mode === "since" && (
            <TextInput
              type="date"
              label="Uploaded on or after"
              value={since}
              onChange={(e) => setSince(e.currentTarget.value)}
              required
            />
          )}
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
