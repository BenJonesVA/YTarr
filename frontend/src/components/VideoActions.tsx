import { Button, Group, Modal, Stack, Text } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { post, type BulkResult, type Video, type VideoAction } from "../api";
import { bytes } from "../format";

export const ACTION_LABEL: Record<VideoAction, string> = {
  download: "Download",
  redownload: "Re-download",
  delete: "Delete files",
  ignore: "Ignore",
  pin: "Keep",
  unpin: "Stop keeping",
};

/** Which actions make sense for a video in this state (the server enforces the same rules). */
export function canDo(v: Video, a: VideoAction): boolean {
  switch (a) {
    case "download":
      return !["downloaded", "downloading", "queued"].includes(v.status);
    case "redownload":
    case "delete":
      return v.status === "downloaded";
    case "ignore":
      return !["downloaded", "ignored"].includes(v.status);
    case "pin":
      return !v.pinned;
    case "unpin":
      return v.pinned;
  }
}

export function useVideoAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ ids, action }: { ids: string[]; action: VideoAction }) =>
      post<BulkResult>("/api/videos/bulk", { ids, action }),
    onSuccess: (r, { action }) => {
      qc.invalidateQueries({ queryKey: ["videos"] });
      qc.invalidateQueries({ queryKey: ["channels"] });
      qc.invalidateQueries({ queryKey: ["queue"] });
      qc.invalidateQueries({ queryKey: ["cleanup"] });
      const freed = action === "delete" && r.freed_bytes ? `, ${bytes(r.freed_bytes)} freed` : "";
      const skipped = r.skipped.length
        ? ` (${r.skipped.length} skipped: ${r.skipped[0].reason})`
        : "";
      notifications.show({
        color: r.done ? "teal" : "orange",
        message: `${ACTION_LABEL[action]}: ${r.done} video(s)${freed}${skipped}`,
      });
    },
    onError: (e) => notifications.show({ color: "red", message: (e as Error).message }),
  });
}

export function ConfirmDelete({
  count,
  size,
  opened,
  onClose,
  onConfirm,
}: {
  count: number;
  size: number;
  opened: boolean;
  onClose: () => void;
  onConfirm: () => void;
}) {
  return (
    <Modal opened={opened} onClose={onClose} title={`Delete ${count} video file(s)?`}>
      <Stack>
        <Text size="sm">
          This removes {bytes(size)} from disk. The video{count === 1 ? "" : "s"} won't be
          downloaded again automatically; use Download to get {count === 1 ? "it" : "them"} back.
        </Text>
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>
            Cancel
          </Button>
          <Button
            color="red"
            onClick={() => {
              onConfirm();
              onClose();
            }}
          >
            Delete
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
