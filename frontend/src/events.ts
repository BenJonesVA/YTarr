import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import type { Progress } from "./api";

type ServerEvent =
  | ({ type: "progress" } & Progress)
  | { type: "video"; id: string; status: string | null }
  | { type: "activity"; level: string; message: string; channel_id: string | null }
  | { type: "job"; id: string; running: boolean }
  | { type: "recommendations"; user_id: number };

/** Live download progress from the server-sent event stream; invalidates queries on changes. */
export function useLiveEvents(): Record<string, Progress> {
  const qc = useQueryClient();
  const [progress, setProgress] = useState<Record<string, Progress>>({});

  useEffect(() => {
    const es = new EventSource("/api/events");
    let pending: number | undefined;
    const refresh = () => {
      // Coalesce bursts (a sync can emit many events) into one refetch.
      window.clearTimeout(pending);
      pending = window.setTimeout(() => {
        qc.invalidateQueries({ queryKey: ["queue"] });
        qc.invalidateQueries({ queryKey: ["channels"] });
        qc.invalidateQueries({ queryKey: ["videos"] });
        qc.invalidateQueries({ queryKey: ["activity"] });
        qc.invalidateQueries({ queryKey: ["jobs"] });
        qc.invalidateQueries({ queryKey: ["health"] });
        qc.invalidateQueries({ queryKey: ["cleanup"] });
        qc.invalidateQueries({ queryKey: ["recommendations"] });
        qc.invalidateQueries({ queryKey: ["requests"] });
      }, 400);
    };
    es.onmessage = (msg) => {
      const ev = JSON.parse(msg.data) as ServerEvent;
      if (ev.type === "progress") {
        setProgress((p) => ({ ...p, [ev.id]: { ...p[ev.id], ...ev } }));
      } else {
        if (ev.type === "video" && ev.status !== "downloading") {
          setProgress((p) => {
            const next = { ...p };
            delete next[ev.id];
            return next;
          });
        }
        refresh();
      }
    };
    return () => {
      es.close();
      window.clearTimeout(pending);
    };
  }, [qc]);

  return progress;
}
