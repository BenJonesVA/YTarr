import {
  Alert,
  Button,
  Divider,
  Group,
  List,
  Modal,
  NumberInput,
  Select,
  SimpleGrid,
  Stack,
  Switch,
  Text,
  TextInput,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import {
  api,
  patch,
  post,
  SPONSORBLOCK_MODES,
  type Channel,
  type ChannelChanges,
  type Settings,
} from "../api";
import { BackfillPicker, backfillFrom, backfillValue, type Backfill } from "./BackfillPicker";

const HEIGHTS = ["2160", "1440", "1080", "720", "480", "360"];
const DEFAULT = "default";

interface Form {
  max_height: string;
  container: string;
  include_shorts: string;
  include_lives: string;
  title_include: string;
  title_exclude: string;
  min_minutes: string;
  max_minutes: string;
  sponsorblock: string;
  member: boolean;
  ignore_watching: boolean;
  paused: boolean;
  backfill: Backfill;
}

const tri = (v: boolean | null) => (v === null ? DEFAULT : v ? "yes" : "no");

function fromChannel(c: Channel): Form {
  return {
    max_height: c.max_height === null ? DEFAULT : String(c.max_height),
    container: c.container ?? DEFAULT,
    include_shorts: tri(c.include_shorts),
    include_lives: tri(c.include_lives),
    title_include: c.title_include ?? "",
    title_exclude: c.title_exclude ?? "",
    min_minutes: c.min_minutes === null ? "" : String(c.min_minutes),
    max_minutes: c.max_minutes === null ? "" : String(c.max_minutes),
    sponsorblock: c.sponsorblock ?? DEFAULT,
    member: c.member,
    ignore_watching: c.ignore_watching,
    paused: c.paused,
    backfill: backfillFrom(c.backfill_mode, c.backfill_value),
  };
}

function toPatch(f: Form, c: Channel): Record<string, unknown> {
  const body: Record<string, unknown> = {
    member: f.member,
    ignore_watching: f.ignore_watching,
    paused: f.paused,
  };
  const clear: string[] = [];
  const pick = (key: string, value: string, parse: (v: string) => unknown) => {
    if (value === DEFAULT || value === "") clear.push(key);
    else body[key] = parse(value);
  };
  pick("max_height", f.max_height, Number);
  pick("container", f.container, String);
  pick("include_shorts", f.include_shorts, (v) => v === "yes");
  pick("include_lives", f.include_lives, (v) => v === "yes");
  pick("title_include", f.title_include.trim(), String);
  pick("title_exclude", f.title_exclude.trim(), String);
  pick("min_minutes", f.min_minutes, Number);
  pick("max_minutes", f.max_minutes, Number);
  pick("sponsorblock", f.sponsorblock, String);
  const value = backfillValue(f.backfill);
  if (f.backfill.mode !== c.backfill_mode || value !== c.backfill_value) {
    body.backfill_mode = f.backfill.mode;
    body.backfill_value = value;
  }
  return { ...body, clear };
}

function ApplyStep({
  channel,
  changes,
  backfillChanged,
  onDone,
}: {
  channel: Channel;
  changes: ChannelChanges;
  backfillChanged: boolean;
  onDone: () => void;
}) {
  const qc = useQueryClient();
  const apply = useMutation({
    mutationFn: () =>
      post<{ queued: number; unqueued?: number; rescanning: boolean }>(
        `/api/channels/${channel.id}/apply`,
      ),
    onSuccess: (r) => {
      notifications.show({
        color: "teal",
        message: r.rescanning
          ? `Listing ${channel.name}'s older videos; matching ones will be queued.`
          : `${r.queued} video(s) queued${r.unqueued ? `, ${r.unqueued} removed from the queue` : ""}.`,
      });
      qc.invalidateQueries({ queryKey: ["videos"] });
      qc.invalidateQueries({ queryKey: ["channels"] });
      qc.invalidateQueries({ queryKey: ["queue"] });
      onDone();
    },
  });
  const deeper = changes.needs_listing && backfillChanged;
  return (
    <Stack>
      <Text size="sm">
        Saved. These settings apply to new uploads from now on. Apply them to videos YTarr has
        already found as well?
      </Text>
      {changes.queue > 0 && (
        <div>
          <Text size="sm" fw={500}>
            {changes.queue} video(s) would be queued for download
          </Text>
          <List size="xs" c="dimmed">
            {changes.queue_examples.map((t) => (
              <List.Item key={t}>{t}</List.Item>
            ))}
          </List>
        </div>
      )}
      {changes.skip > 0 && (
        <div>
          <Text size="sm" fw={500}>
            {changes.skip} queued video(s) would be taken off the queue
          </Text>
          <List size="xs" c="dimmed">
            {changes.skip_examples.map((t) => (
              <List.Item key={t}>{t}</List.Item>
            ))}
          </List>
        </div>
      )}
      {deeper && (
        <Alert color="blue">
          The new backfill setting reaches further back than YTarr has listed. Applying lists the
          channel's older videos first, then queues the ones that match.
        </Alert>
      )}
      <Text size="xs" c="dimmed">
        Downloaded, deleted, ignored and manually queued videos are never changed.
      </Text>
      {apply.error && <Alert color="red">{(apply.error as Error).message}</Alert>}
      <Group justify="flex-end">
        <Button variant="default" onClick={onDone}>
          Not now
        </Button>
        <Button loading={apply.isPending} onClick={() => apply.mutate()}>
          Apply to existing videos
        </Button>
      </Group>
    </Stack>
  );
}

export function ChannelSettingsModal({
  channel,
  opened,
  onClose,
}: {
  channel: Channel;
  opened: boolean;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const defaults = useQuery({
    queryKey: ["settings"],
    queryFn: () => api<Settings>("/api/settings"),
  });
  const [form, setForm] = useState<Form>(() => fromChannel(channel));
  const [result, setResult] = useState<{ changes: ChannelChanges; backfillChanged: boolean }>();

  useEffect(() => {
    if (opened) {
      setForm(fromChannel(channel));
      setResult(undefined);
    }
    // Reset only when the modal opens, not on every background refetch.
  }, [opened]);

  const save = useMutation({
    mutationFn: () =>
      patch<Channel & { changes: ChannelChanges }>(
        `/api/channels/${channel.id}`,
        toPatch(form, channel),
      ),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ["channels"] });
      if (r.ignore_watching !== channel.ignore_watching) {
        for (const key of ["videos", "channel-stats", "stats", "cleanup", "recommendations"])
          qc.invalidateQueries({ queryKey: [key] });
      }
      const backfillChanged =
        r.backfill_mode !== channel.backfill_mode || r.backfill_value !== channel.backfill_value;
      const c = r.changes;
      if (r.initial_sync_done && (c.queue || c.skip || (c.needs_listing && backfillChanged))) {
        setResult({ changes: c, backfillChanged });
      } else {
        notifications.show({ color: "teal", message: "Channel settings saved." });
        onClose();
      }
    },
  });

  const d = defaults.data;
  const set = <K extends keyof Form>(k: K, v: Form[K]) => setForm((f) => ({ ...f, [k]: v }));
  const yesNo = (on: boolean | undefined, yes: string, no: string) => [
    { value: DEFAULT, label: `Default (${on ? yes : no})` },
    { value: "yes", label: yes },
    { value: "no", label: no },
  ];

  return (
    <Modal
      opened={opened}
      onClose={onClose}
      title={result ? "Apply to existing videos?" : `${channel.name} settings`}
      size="lg"
    >
      {result ? (
        <ApplyStep
          channel={channel}
          changes={result.changes}
          backfillChanged={result.backfillChanged}
          onDone={onClose}
        />
      ) : (
        <Stack>
          <Text size="xs" c="dimmed">
            "Default" follows the global setting on the Settings page.
          </Text>
          <SimpleGrid cols={{ base: 1, sm: 2 }}>
            <Select
              label="Maximum quality"
              value={form.max_height}
              onChange={(v) => set("max_height", v ?? DEFAULT)}
              data={[
                { value: DEFAULT, label: `Default (${d?.max_height ?? "…"}p)` },
                ...HEIGHTS.map((h) => ({ value: h, label: `${h}p` })),
              ]}
              allowDeselect={false}
            />
            <Select
              label="Container"
              value={form.container}
              onChange={(v) => set("container", v ?? DEFAULT)}
              data={[
                { value: DEFAULT, label: `Default (${d?.container ?? "…"})` },
                { value: "mp4", label: "mp4" },
                { value: "mkv", label: "mkv" },
              ]}
              allowDeselect={false}
            />
            <Select
              label="Shorts"
              value={form.include_shorts}
              onChange={(v) => set("include_shorts", v ?? DEFAULT)}
              data={yesNo(d?.include_shorts, "Download", "Skip")}
              allowDeselect={false}
            />
            <Select
              label="Livestream recordings"
              value={form.include_lives}
              onChange={(v) => set("include_lives", v ?? DEFAULT)}
              data={yesNo(d?.include_lives, "Download", "Skip")}
              allowDeselect={false}
            />
            <TextInput
              label="Only titles matching"
              description="Regular expression, case-insensitive"
              placeholder={d?.title_include ? `Default: ${d.title_include}` : "Any title"}
              value={form.title_include}
              onChange={(e) => set("title_include", e.currentTarget.value)}
            />
            <TextInput
              label="Skip titles matching"
              description="e.g. #shorts|trailer|podcast"
              placeholder={d?.title_exclude ? `Default: ${d.title_exclude}` : "Nothing skipped"}
              value={form.title_exclude}
              onChange={(e) => set("title_exclude", e.currentTarget.value)}
            />
            <NumberInput
              label="Skip shorter than (minutes)"
              description="0 for no limit on this channel"
              placeholder={d?.min_minutes ? `Default: ${d.min_minutes}` : "Default: no limit"}
              min={0}
              max={6000}
              value={form.min_minutes}
              onChange={(v) => set("min_minutes", String(v))}
            />
            <NumberInput
              label="Skip longer than (minutes)"
              description="0 for no limit on this channel"
              placeholder={d?.max_minutes ? `Default: ${d.max_minutes}` : "Default: no limit"}
              min={0}
              max={6000}
              value={form.max_minutes}
              onChange={(v) => set("max_minutes", String(v))}
            />
            <Select
              label="SponsorBlock"
              value={form.sponsorblock}
              onChange={(v) => set("sponsorblock", v ?? DEFAULT)}
              data={[
                {
                  value: DEFAULT,
                  label: `Default (${SPONSORBLOCK_MODES.find((m) => m.value === d?.sponsorblock)?.label.toLowerCase() ?? "…"})`,
                },
                ...SPONSORBLOCK_MODES,
              ]}
              allowDeselect={false}
            />
          </SimpleGrid>
          <Divider />
          <BackfillPicker
            value={form.backfill}
            onChange={(b) => set("backfill", b)}
            label="Existing videos (backfill)"
            playlist={channel.kind === "playlist"}
          />
          <Divider />
          <Switch
            label={
              channel.kind === "playlist"
                ? "I'm a member of the channels in this playlist"
                : "I'm a member of this channel"
            }
            description="Off: members-only videos are skipped. On: YTarr downloads them, which needs cookies from the member account on the Settings page."
            checked={form.member}
            onChange={(e) => set("member", e.currentTarget.checked)}
          />
          <Switch
            label="Ignore watching"
            description="For things like music videos. They still download, but don't count as unwatched, show up in Continue watching or Up next, or match cleanup rules about watching."
            checked={form.ignore_watching}
            onChange={(e) => set("ignore_watching", e.currentTarget.checked)}
          />
          <Switch
            label="Paused"
            description="Don't check this channel for new uploads or download its queued videos."
            checked={form.paused}
            onChange={(e) => set("paused", e.currentTarget.checked)}
          />
          {save.error && <Alert color="red">{(save.error as Error).message}</Alert>}
          <Group justify="flex-end">
            <Button variant="default" onClick={onClose}>
              Cancel
            </Button>
            <Button loading={save.isPending} onClick={() => save.mutate()}>
              Save
            </Button>
          </Group>
        </Stack>
      )}
    </Modal>
  );
}
