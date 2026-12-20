import {
  Alert,
  Badge,
  Button,
  Card,
  FileButton,
  Group,
  Loader,
  NumberInput,
  Progress,
  Select,
  SimpleGrid,
  Stack,
  Switch,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconCookie, IconRefresh } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type ReactNode } from "react";
import { api, del, post, put, type Settings, type SystemInfo } from "../api";
import { ago, bytes } from "../format";

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <Card withBorder padding="lg">
      <Title order={4} mb="md">
        {title}
      </Title>
      <Stack>{children}</Stack>
    </Card>
  );
}

function SystemCard() {
  const qc = useQueryClient();
  const sys = useQuery({
    queryKey: ["system"],
    queryFn: () => api<SystemInfo>("/api/system"),
    refetchInterval: (q) => (q.state.data?.ytdlp.updating ? 2_000 : 30_000),
  });
  const update = useMutation({
    mutationFn: (install: boolean) => post<SystemInfo["ytdlp"]>(`/api/system/ytdlp/check?update=${install}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["system"] }),
    onError: (e) => notifications.show({ color: "red", message: (e as Error).message }),
  });
  if (!sys.data) return <Loader />;
  const { ytdlp, disk } = sys.data;
  const outdated = ytdlp.latest && ytdlp.installed && ytdlp.latest !== ytdlp.installed;
  return (
    <Section title="System">
      <Group justify="space-between">
        <div>
          <Text fw={500}>
            yt-dlp {ytdlp.installed ?? "…"}{" "}
            {outdated ? (
              <Badge color="orange" ml={6}>
                {ytdlp.latest} available
              </Badge>
            ) : ytdlp.latest ? (
              <Badge color="teal" variant="light" ml={6}>
                up to date
              </Badge>
            ) : null}
          </Text>
          <Text size="xs" c="dimmed">
            {ytdlp.source === "updated" ? "Self-updated copy" : "Copy bundled with the image"} · last
            checked {ago(ytdlp.last_check)}
          </Text>
          {ytdlp.last_error && (
            <Text size="xs" c="red">
              {ytdlp.last_error}
            </Text>
          )}
        </div>
        <Group>
          <Button variant="default" onClick={() => update.mutate(false)} loading={update.isPending}>
            Check
          </Button>
          <Button
            leftSection={<IconRefresh size={16} />}
            loading={ytdlp.updating}
            onClick={() => update.mutate(true)}
          >
            Update now
          </Button>
        </Group>
      </Group>
      {disk && (
        <div>
          <Group justify="space-between" mb={4}>
            <Text size="sm">Media disk ({sys.data.media_dir})</Text>
            <Text size="sm" c="dimmed">
              {bytes(disk.free)} free of {bytes(disk.total)}
            </Text>
          </Group>
          <Progress value={(disk.used / disk.total) * 100} color={disk.free < 20e9 ? "red" : "blue"} />
        </div>
      )}
      {!sys.data.media_available && (
        <Alert color="red">The media folder looks empty or unmounted. Check your volume mapping.</Alert>
      )}
      <Text size="xs" c="dimmed">
        YTarr {sys.data.version} · library folder {sys.data.library_dir}
      </Text>
    </Section>
  );
}

function CookiesCard({ present }: { present: boolean }) {
  const qc = useQueryClient();
  const upload = useMutation({
    mutationFn: (file: File) => {
      const body = new FormData();
      body.append("file", file);
      return api("/api/settings/cookies", { method: "POST", body });
    },
    onSuccess: () => {
      notifications.show({ color: "teal", message: "Cookies saved" });
      qc.invalidateQueries({ queryKey: ["settings"] });
    },
    onError: (e) => notifications.show({ color: "red", message: (e as Error).message }),
  });
  const remove = useMutation({
    mutationFn: () => del("/api/settings/cookies"),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["settings"] }),
  });
  return (
    <Section title="YouTube cookies">
      <Text size="sm" c="dimmed">
        Optional. A cookies.txt (Netscape format) exported from a browser signed in to YouTube lets
        YTarr download age-restricted or members-only videos, and can help when YouTube asks for a
        bot check. Use a secondary account. The file stays on this server and never appears in logs.
      </Text>
      <Group>
        <Badge color={present ? "teal" : "gray"} leftSection={<IconCookie size={12} />}>
          {present ? "Cookies uploaded" : "No cookies"}
        </Badge>
        <FileButton onChange={(f) => f && upload.mutate(f)} accept=".txt,text/plain">
          {(props) => (
            <Button {...props} variant="default" size="xs" loading={upload.isPending}>
              {present ? "Replace" : "Upload cookies.txt"}
            </Button>
          )}
        </FileButton>
        {present && (
          <Button size="xs" variant="subtle" color="red" onClick={() => remove.mutate()}>
            Remove
          </Button>
        )}
      </Group>
    </Section>
  );
}

export function SettingsPage() {
  const qc = useQueryClient();
  const settings = useQuery({ queryKey: ["settings"], queryFn: () => api<Settings>("/api/settings") });
  const [form, setForm] = useState<Settings | null>(null);
  useEffect(() => {
    if (settings.data) setForm(settings.data);
  }, [settings.data]);
  const save = useMutation({
    mutationFn: (s: Settings) => put<Settings>("/api/settings", s),
    onSuccess: (s) => {
      qc.setQueryData(["settings"], s);
      notifications.show({ color: "teal", message: "Settings saved" });
    },
  });

  if (!form) return <Loader />;
  const set = <K extends keyof Settings>(k: K, v: Settings[K]) => setForm({ ...form, [k]: v });
  const num = (k: keyof Settings) => (v: number | string) => set(k, Number(v) as never);
  const dirty = JSON.stringify(form) !== JSON.stringify(settings.data);

  return (
    <Stack maw={900}>
      <Group justify="space-between">
        <Title order={2}>Settings</Title>
        <Button disabled={!dirty} loading={save.isPending} onClick={() => save.mutate(form)}>
          Save changes
        </Button>
      </Group>
      {save.error && <Alert color="red">{(save.error as Error).message}</Alert>}

      <Section title="Downloads (defaults for every channel)">
        <SimpleGrid cols={{ base: 1, sm: 2 }}>
          <Select
            label="Maximum quality"
            value={String(form.max_height)}
            onChange={(v) => v && set("max_height", Number(v))}
            data={["2160", "1440", "1080", "720", "480", "360"].map((h) => ({
              value: h,
              label: `${h}p`,
            }))}
          />
          <Select
            label="Container"
            value={form.container}
            onChange={(v) => v && set("container", v as Settings["container"])}
            data={[
              { value: "mp4", label: "MP4 (H.264, plays everywhere)" },
              { value: "mkv", label: "MKV (best codecs, VP9/AV1)" },
            ]}
          />
        </SimpleGrid>
        <Switch
          label="Download Shorts"
          checked={form.include_shorts}
          onChange={(e) => set("include_shorts", e.currentTarget.checked)}
        />
        <Switch
          label="Download livestream recordings"
          checked={form.include_lives}
          onChange={(e) => set("include_lives", e.currentTarget.checked)}
        />
        <SimpleGrid cols={{ base: 1, sm: 2 }}>
          <TextInput
            label="Only titles matching (regex)"
            placeholder="optional"
            value={form.title_include ?? ""}
            onChange={(e) => set("title_include", e.currentTarget.value || null)}
          />
          <TextInput
            label="Skip titles matching (regex)"
            placeholder="e.g. #shorts|trailer"
            value={form.title_exclude ?? ""}
            onChange={(e) => set("title_exclude", e.currentTarget.value || null)}
          />
        </SimpleGrid>
        <Switch
          label="Download subtitles"
          checked={form.write_subtitles}
          onChange={(e) => set("write_subtitles", e.currentTarget.checked)}
        />
        {form.write_subtitles && (
          <TextInput
            label="Subtitle languages"
            description="Comma-separated language codes, e.g. en, de"
            value={form.subtitle_langs}
            maw={320}
            onChange={(e) => set("subtitle_langs", e.currentTarget.value)}
          />
        )}
      </Section>

      <Section title="Schedule and politeness">
        <SimpleGrid cols={{ base: 1, sm: 3 }}>
          <NumberInput
            label="Check feeds every (minutes)"
            min={10}
            max={1440}
            value={form.rss_interval_minutes}
            onChange={num("rss_interval_minutes")}
          />
          <NumberInput
            label="Full channel sync every (hours)"
            min={1}
            max={168}
            value={form.full_sync_hours}
            onChange={num("full_sync_hours")}
          />
          <NumberInput
            label="Simultaneous downloads"
            min={1}
            max={4}
            value={form.concurrency}
            onChange={num("concurrency")}
          />
          <NumberInput
            label="Pause between downloads (seconds)"
            min={0}
            max={3600}
            value={form.download_gap_seconds}
            onChange={num("download_gap_seconds")}
          />
          <NumberInput
            label="Pause between YouTube requests (s)"
            min={0}
            max={30}
            step={0.5}
            decimalScale={1}
            value={form.sleep_requests_seconds}
            onChange={num("sleep_requests_seconds")}
          />
          <TextInput
            label="Bandwidth limit"
            placeholder="unlimited, or e.g. 5M"
            value={form.rate_limit ?? ""}
            onChange={(e) => set("rate_limit", e.currentTarget.value || null)}
          />
        </SimpleGrid>
        <Switch
          label="Update yt-dlp automatically (daily)"
          description="YouTube changes often; an outdated yt-dlp is the most common cause of failed downloads."
          checked={form.ytdlp_auto_update}
          onChange={(e) => set("ytdlp_auto_update", e.currentTarget.checked)}
        />
      </Section>

      <Section title="Library">
        <TextInput
          label="Folder inside the media volume"
          description="Point a Plex TV Shows library at this folder."
          value={form.library_subdir}
          onChange={(e) => set("library_subdir", e.currentTarget.value)}
        />
      </Section>

      <CookiesCard present={settings.data?.cookies_present ?? false} />
      <SystemCard />
    </Stack>
  );
}
