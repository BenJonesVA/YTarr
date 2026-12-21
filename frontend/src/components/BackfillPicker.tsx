import { NumberInput, SegmentedControl, Stack, Text, TextInput } from "@mantine/core";
import type { BackfillMode } from "../api";

const HELP: Record<BackfillMode, string> = {
  none: "Only download videos uploaded after subscribing.",
  last_n: "Also download this many of the channel's most recent existing videos.",
  since: "Also download existing videos uploaded on or after this date.",
  all: "Download the channel's entire back catalogue. Can be a lot of disk space.",
};

const PLAYLIST_HELP: Record<BackfillMode, string> = {
  none: "Only download videos added to the playlist after following it.",
  last_n: "Also download this many of the playlist's most recently uploaded videos.",
  since: "Also download videos in the playlist uploaded on or after this date.",
  all: "Download the whole playlist.",
};

export interface Backfill {
  mode: BackfillMode;
  count: number | string;
  since: string;
}

export const backfillValue = (b: Backfill): string | null =>
  b.mode === "last_n" ? String(b.count) : b.mode === "since" ? b.since : null;

export const backfillFrom = (mode: BackfillMode, value: string | null): Backfill => ({
  mode,
  count: mode === "last_n" && value ? Number(value) : 5,
  since: mode === "since" && value ? value : "",
});

export function BackfillPicker({
  value,
  onChange,
  label = "Existing videos",
  playlist = false,
}: {
  value: Backfill;
  onChange: (b: Backfill) => void;
  label?: string;
  /** Word the help for a playlist rather than a channel. */
  playlist?: boolean;
}) {
  return (
    <Stack gap="xs">
      <div>
        <Text size="sm" fw={500} mb={4}>
          {label}
        </Text>
        <SegmentedControl
          fullWidth
          value={value.mode}
          onChange={(m) => onChange({ ...value, mode: m as BackfillMode })}
          data={[
            { value: "none", label: "None" },
            { value: "last_n", label: "Latest N" },
            { value: "since", label: "Since date" },
            { value: "all", label: "All" },
          ]}
        />
        <Text size="xs" c="dimmed" mt={6}>
          {(playlist ? PLAYLIST_HELP : HELP)[value.mode]}
        </Text>
      </div>
      {value.mode === "last_n" && (
        <NumberInput
          label="How many"
          min={1}
          max={5000}
          value={value.count}
          onChange={(count) => onChange({ ...value, count })}
        />
      )}
      {value.mode === "since" && (
        <TextInput
          type="date"
          label="Uploaded on or after"
          value={value.since}
          onChange={(e) => onChange({ ...value, since: e.currentTarget.value })}
          required
        />
      )}
    </Stack>
  );
}
