import dayjs from "dayjs";
import {
  Alert,
  Badge,
  Button,
  Card,
  FileButton,
  Group,
  Loader,
  MultiSelect,
  NumberInput,
  Select,
  SimpleGrid,
  Stack,
  Switch,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconCookie } from "@tabler/icons-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type ReactNode } from "react";
import {
  api,
  del,
  put,
  SPONSORBLOCK_CATEGORIES,
  SPONSORBLOCK_MODES,
  type Settings,
  type SponsorBlockMode,
} from "../api";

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

function CookiesCard({ present, expires }: { present: boolean; expires: string | null }) {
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
        {present && expires && (
          <Badge
            variant="light"
            color={
              dayjs(expires).isBefore(dayjs())
                ? "red"
                : dayjs(expires).diff(dayjs(), "day") < 14
                  ? "yellow"
                  : "gray"
            }
          >
            {dayjs(expires).isBefore(dayjs())
              ? "Sign-in expired"
              : `Sign-in expires ${dayjs(expires).fromNow()}`}
          </Badge>
        )}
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
  const settings = useQuery({
    queryKey: ["settings"],
    queryFn: () => api<Settings>("/api/settings"),
  });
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
  // Empty or 0 means no limit.
  const minutes = (k: "min_minutes" | "max_minutes") => (v: number | string) =>
    set(k, v === "" || Number(v) === 0 ? null : Number(v));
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
        <SimpleGrid cols={{ base: 1, sm: 2 }}>
          <NumberInput
            label="Skip videos shorter than (minutes)"
            description="Shorts aren't affected; they have their own switch"
            placeholder="No limit"
            min={0}
            max={6000}
            value={form.min_minutes ?? ""}
            onChange={minutes("min_minutes")}
          />
          <NumberInput
            label="Skip videos longer than (minutes)"
            description="Handy for multi-hour stream recordings"
            placeholder="No limit"
            min={0}
            max={6000}
            value={form.max_minutes ?? ""}
            onChange={minutes("max_minutes")}
          />
        </SimpleGrid>
        <SimpleGrid cols={{ base: 1, sm: 2 }}>
          <Select
            label="SponsorBlock"
            description="Uses community-submitted segments from sponsor.ajay.app"
            value={form.sponsorblock}
            onChange={(v) => v && set("sponsorblock", v as SponsorBlockMode)}
            data={SPONSORBLOCK_MODES}
            allowDeselect={false}
          />
          {form.sponsorblock !== "off" && (
            <MultiSelect
              label="Segments"
              description={
                form.sponsorblock === "remove"
                  ? "Cut from the video. Separate subtitle files aren't adjusted."
                  : "Shown as chapters in Plex and the player"
              }
              value={form.sponsorblock_categories}
              onChange={(v) => set("sponsorblock_categories", v)}
              data={SPONSORBLOCK_CATEGORIES}
              error={form.sponsorblock_categories.length ? undefined : "Pick at least one"}
            />
          )}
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
          <NumberInput
            label="Run cleanup rules every (hours)"
            min={1}
            max={168}
            value={form.cleanup_interval_hours}
            onChange={num("cleanup_interval_hours")}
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
        <Switch
          label="Check for new YTarr releases (daily)"
          description="Asks GitHub for the latest release and shows it on the System page."
          checked={form.update_check}
          onChange={(e) => set("update_check", e.currentTarget.checked)}
        />
        <Switch
          label="Check the software YTarr runs for known vulnerabilities (daily)"
          description="Sends package names and versions to OSV.dev and shows the results on the Dependencies page."
          checked={form.dependency_check}
          onChange={(e) => set("dependency_check", e.currentTarget.checked)}
        />
        <Group align="flex-end">
          <Switch
            label="Back up the database every night"
            description="Zipped copies go to the backups folder in your config volume"
            checked={form.backup_enabled}
            onChange={(e) => set("backup_enabled", e.currentTarget.checked)}
          />
          <NumberInput
            label="Backups to keep"
            min={1}
            max={90}
            w={140}
            value={form.backup_keep}
            onChange={num("backup_keep")}
          />
        </Group>
      </Section>

      <Section title="PO tokens">
        <Text size="sm" c="dimmed">
          YouTube asks for a proof-of-origin token when streaming video to some of its apps. Without
          one, downloads can fail with 403 errors or come out in low quality. YTarr runs a token
          provider for yt-dlp inside the container; the System page shows whether it's working.
        </Text>
        <SimpleGrid cols={{ base: 1, sm: 2 }}>
          <Select
            label="PO token provider"
            allowDeselect={false}
            data={[
              { value: "builtin", label: "Built in (recommended)" },
              { value: "external", label: "My own provider server" },
              { value: "off", label: "Off" },
            ]}
            value={form.pot_provider}
            onChange={(v) => v && set("pot_provider", v as Settings["pot_provider"])}
          />
          {form.pot_provider === "external" && (
            <TextInput
              label="Provider server address"
              description="A bgutil-ytdlp-pot-provider server (version 2), as YTarr reaches it"
              placeholder="http://bgutil-provider:4416"
              value={form.pot_url ?? ""}
              onChange={(e) => set("pot_url", e.currentTarget.value || null)}
            />
          )}
        </SimpleGrid>
      </Section>

      <Section title="Library">
        <TextInput
          label="Folder inside the media volume"
          description="Point a Plex TV Shows library at this folder, then connect it on the Plex page."
          value={form.library_subdir}
          onChange={(e) => set("library_subdir", e.currentTarget.value)}
        />
      </Section>

      <CookiesCard
        present={settings.data?.cookies_present ?? false}
        expires={settings.data?.cookies_expire_at ?? null}
      />
    </Stack>
  );
}
