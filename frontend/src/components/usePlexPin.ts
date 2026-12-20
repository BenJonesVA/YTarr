import { notifications } from "@mantine/notifications";
import { useEffect, useRef, useState } from "react";
import { api, post } from "../api";

const TIMEOUT = 5 * 60_000;

/**
 * Sign in on plex.tv in a popup while the server polls for the result.
 * `base` is the PIN endpoint: POST `${base}` starts, GET `${base}/{id}` answers {done}.
 */
export function usePlexPin<T extends { done: boolean }>(base: string, onDone: (r: T) => void) {
  const [waiting, setWaiting] = useState(false);
  const timer = useRef<number | null>(null);
  useEffect(() => () => void (timer.current && window.clearInterval(timer.current)), []);

  const start = async () => {
    // Open the popup in the click handler so browsers don't block it; point it at Plex next.
    const popup = window.open("", "plex-auth", "width=600,height=750");
    try {
      const pin = await post<{ id: number; auth_url: string }>(base);
      if (popup) popup.location.href = pin.auth_url;
      else window.open(pin.auth_url, "_blank");
      setWaiting(true);
      const started = Date.now();
      timer.current = window.setInterval(async () => {
        const stop = () => {
          if (timer.current) window.clearInterval(timer.current);
          setWaiting(false);
        };
        if (Date.now() - started > TIMEOUT) {
          stop();
          notifications.show({ color: "orange", message: "Plex sign-in timed out" });
          return;
        }
        try {
          const r = await api<T>(`${base}/${pin.id}`);
          if (r.done) {
            stop();
            popup?.close();
            onDone(r);
          }
        } catch (e) {
          stop();
          popup?.close();
          notifications.show({ color: "red", message: (e as Error).message });
        }
      }, 2000);
    } catch (e) {
      popup?.close();
      notifications.show({ color: "red", message: (e as Error).message });
    }
  };
  return { start, waiting };
}
