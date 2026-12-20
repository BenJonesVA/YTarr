import dayjs from "dayjs";
import relativeTime from "dayjs/plugin/relativeTime";

dayjs.extend(relativeTime);

export function bytes(n: number | null | undefined): string {
  if (!n) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  let v = n;
  while (v >= 1000 && i < units.length - 1) {
    v /= 1000;
    i++;
  }
  return `${v.toFixed(v < 10 && i > 0 ? 1 : 0)} ${units[i]}`;
}

export function ago(iso: string | null | undefined): string {
  return iso ? dayjs(iso).fromNow() : "never";
}

export function date(iso: string | null | undefined): string {
  return iso ? dayjs(iso).format("YYYY-MM-DD") : "—";
}

export function duration(s: number | null | undefined): string {
  if (!s) return "";
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = Math.floor(s % 60);
  const mm = h ? String(m).padStart(2, "0") : String(m);
  return `${h ? `${h}:` : ""}${mm}:${String(sec).padStart(2, "0")}`;
}

export function eta(s: number | null | undefined): string {
  if (s == null) return "";
  return s > 3600 ? `${Math.round(s / 3600)}h` : s > 60 ? `${Math.round(s / 60)}m` : `${s}s`;
}

export const statusColor: Record<string, string> = {
  downloaded: "teal",
  downloading: "blue",
  queued: "indigo",
  failed: "red",
  skipped: "gray",
  ignored: "dark",
  deleted: "orange",
  discovered: "gray",
};
