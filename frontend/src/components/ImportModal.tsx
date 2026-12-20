import {
  Alert,
  Badge,
  Button,
  Checkbox,
  FileButton,
  Group,
  List,
  Modal,
  ScrollArea,
  Stack,
  Table,
  Text,
  TextInput,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconFileUpload, IconSearch } from "@tabler/icons-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { api, post, type ImportRow } from "../api";
import { BackfillPicker, backfillValue, type Backfill } from "./BackfillPicker";

export function ImportModal({ opened, onClose }: { opened: boolean; onClose: () => void }) {
  const qc = useQueryClient();
  const [rows, setRows] = useState<ImportRow[] | null>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [filter, setFilter] = useState("");
  const [backfill, setBackfill] = useState<Backfill>({ mode: "none", count: 5, since: "" });

  const reset = () => {
    setRows(null);
    setPicked(new Set());
    setFilter("");
  };
  const close = () => {
    reset();
    onClose();
  };

  const parse = useMutation({
    mutationFn: (file: File) => {
      const body = new FormData();
      body.append("file", file);
      return api<{ channels: ImportRow[] }>("/api/channels/import/parse", { method: "POST", body });
    },
    onSuccess: (r) => {
      setRows(r.channels);
      setPicked(new Set(r.channels.filter((c) => !c.subscribed).map((c) => c.id)));
    },
  });
  const run = useMutation({
    mutationFn: () =>
      post<{ added: number; skipped: number }>("/api/channels/import", {
        channels: (rows ?? [])
          .filter((r) => picked.has(r.id))
          .map(({ id, name }) => ({ id, name })),
        backfill_mode: backfill.mode,
        backfill_value: backfillValue(backfill),
      }),
    onSuccess: (r) => {
      notifications.show({
        color: "teal",
        title: `Imported ${r.added} channel(s)`,
        message: "They sync one at a time in the background, a few seconds apart.",
      });
      qc.invalidateQueries({ queryKey: ["channels"] });
      close();
    },
  });

  const shown = useMemo(
    () => (rows ?? []).filter((r) => r.name.toLowerCase().includes(filter.toLowerCase())),
    [rows, filter],
  );
  const toggle = (id: string, on: boolean) =>
    setPicked((cur) => {
      const next = new Set(cur);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });
  const selectable = shown.filter((r) => !r.subscribed);
  const allShown = selectable.length > 0 && selectable.every((r) => picked.has(r.id));

  return (
    <Modal opened={opened} onClose={close} title="Import YouTube subscriptions" size="xl">
      {rows === null ? (
        <Stack>
          <Text size="sm">Bring in the channels you're subscribed to on YouTube:</Text>
          <List size="sm" type="ordered">
            <List.Item>
              Go to <b>takeout.google.com</b>, click "Deselect all", then tick only{" "}
              <b>YouTube and YouTube Music</b>.
            </List.Item>
            <List.Item>
              Under "All YouTube data included", keep only <b>subscriptions</b>.
            </List.Item>
            <List.Item>
              Export, download the archive, and find <code>subscriptions.csv</code> inside it.
            </List.Item>
          </List>
          <Text size="xs" c="dimmed">
            You'll pick which channels to add before anything happens.
          </Text>
          {parse.error && <Alert color="red">{(parse.error as Error).message}</Alert>}
          <Group justify="flex-end">
            <FileButton onChange={(f) => f && parse.mutate(f)} accept=".csv,text/csv">
              {(props) => (
                <Button
                  {...props}
                  leftSection={<IconFileUpload size={16} />}
                  loading={parse.isPending}
                >
                  Choose subscriptions.csv
                </Button>
              )}
            </FileButton>
          </Group>
        </Stack>
      ) : (
        <Stack>
          <Group justify="space-between">
            <Text size="sm">
              {rows.length} channel(s) in the file
              {rows.some((r) => r.subscribed) &&
                `, ${rows.filter((r) => r.subscribed).length} already added`}
              . {picked.size} selected.
            </Text>
            <TextInput
              size="xs"
              placeholder="Filter"
              leftSection={<IconSearch size={14} />}
              value={filter}
              onChange={(e) => setFilter(e.currentTarget.value)}
            />
          </Group>
          <ScrollArea h={320} type="auto">
            <Table verticalSpacing={4} stickyHeader>
              <Table.Thead>
                <Table.Tr>
                  <Table.Th w={36}>
                    <Checkbox
                      aria-label="Select all"
                      checked={allShown}
                      onChange={(e) => {
                        const on = e.currentTarget.checked;
                        setPicked((cur) => {
                          const next = new Set(cur);
                          for (const r of selectable) {
                            if (on) next.add(r.id);
                            else next.delete(r.id);
                          }
                          return next;
                        });
                      }}
                    />
                  </Table.Th>
                  <Table.Th>Channel</Table.Th>
                  <Table.Th />
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {shown.map((r) => (
                  <Table.Tr key={r.id}>
                    <Table.Td>
                      <Checkbox
                        aria-label={`Import ${r.name}`}
                        disabled={r.subscribed}
                        checked={r.subscribed || picked.has(r.id)}
                        onChange={(e) => toggle(r.id, e.currentTarget.checked)}
                      />
                    </Table.Td>
                    <Table.Td>
                      <Text size="sm">{r.name}</Text>
                    </Table.Td>
                    <Table.Td>
                      {r.subscribed && (
                        <Badge size="xs" variant="light" color="gray">
                          already added
                        </Badge>
                      )}
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </ScrollArea>
          <BackfillPicker
            value={backfill}
            onChange={setBackfill}
            label="Existing videos, for every imported channel"
          />
          {picked.size > 25 && backfill.mode !== "none" && (
            <Alert color="orange">
              Backfilling {picked.size} channels at once can mean a lot of downloads and disk space.
              You can change backfill per channel later instead.
            </Alert>
          )}
          {run.error && <Alert color="red">{(run.error as Error).message}</Alert>}
          <Group justify="space-between">
            <Button variant="subtle" color="gray" onClick={reset}>
              Choose another file
            </Button>
            <Group>
              <Button variant="default" onClick={close}>
                Cancel
              </Button>
              <Button
                disabled={picked.size === 0}
                loading={run.isPending}
                onClick={() => run.mutate()}
              >
                Import {picked.size} channel(s)
              </Button>
            </Group>
          </Group>
        </Stack>
      )}
    </Modal>
  );
}
