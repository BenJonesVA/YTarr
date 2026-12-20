import { Alert, Button, Group, Modal, Stack, TextInput, Textarea } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { post, type ChannelRequest } from "../api";

export const requestOutcome: Record<ChannelRequest["status"], string> = {
  pending: "Requested: an admin will review it",
  approved: "Added: downloads start shortly",
  added: "YTarr already has this channel",
  declined: "Declined",
};

/** Ask for a channel (any URL or @handle). Admins and auto-approved users get it added at once. */
export function useRequestChannel() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { channel: string; note?: string }) =>
      post<ChannelRequest>("/api/requests", body),
    onSuccess: (r) => {
      notifications.show({
        color: r.status === "pending" ? "blue" : "teal",
        title: r.name,
        message: requestOutcome[r.status],
      });
      qc.invalidateQueries({ queryKey: ["requests"] });
      qc.invalidateQueries({ queryKey: ["recommendations"] });
      qc.invalidateQueries({ queryKey: ["channels"] });
    },
  });
}

export function RequestChannelModal({ opened, onClose }: { opened: boolean; onClose: () => void }) {
  const [channel, setChannel] = useState("");
  const [note, setNote] = useState("");
  const request = useRequestChannel();
  const close = () => {
    request.reset();
    setChannel("");
    setNote("");
    onClose();
  };
  return (
    <Modal opened={opened} onClose={close} title="Request a channel">
      <Stack
        component="form"
        onSubmit={(e) => {
          e.preventDefault();
          request.mutate({ channel, note: note || undefined }, { onSuccess: close });
        }}
      >
        {request.error && <Alert color="red">{(request.error as Error).message}</Alert>}
        <TextInput
          label="Channel"
          description="A channel link, an @handle, or a link to one of its videos"
          placeholder="@BlenderOfficial"
          value={channel}
          onChange={(e) => setChannel(e.currentTarget.value)}
          required
          data-autofocus
        />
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
