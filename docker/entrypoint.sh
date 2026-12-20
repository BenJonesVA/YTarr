#!/bin/sh
# Run YTarr as PUID:PGID so downloaded files are owned by the right host user.
set -eu

PUID="${PUID:-1000}"
PGID="${PGID:-1000}"

if [ "$(id -u)" = "0" ]; then
  if ! getent group "$PGID" >/dev/null; then
    groupadd -o -g "$PGID" ytarr
  fi
  if ! getent passwd "$PUID" >/dev/null; then
    useradd -o -u "$PUID" -g "$PGID" -d /config/home -s /usr/sbin/nologin ytarr
  fi
  mkdir -p /config/home /config/cache
  # Only the config volume is chowned; the media volume is left as the host set it up.
  chown -R "$PUID:$PGID" /config
  if ! gosu "$PUID:$PGID" test -w /media; then
    echo "WARNING: /media is not writable by $PUID:$PGID; downloads will fail." >&2
  fi
  exec gosu "$PUID:$PGID" "$@"
fi
exec "$@"
