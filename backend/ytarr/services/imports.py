"""Import subscriptions from a Google Takeout ``subscriptions.csv``.

Takeout's columns are "Channel Id, Channel Url, Channel Title", but the header is translated into
the account's language, so rows are read by shape: the cell that is a channel id, and the last
cell that is neither the id nor a URL as the title (Takeout puts the title last)."""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass

from ytarr.services.youtube_urls import is_channel_id

_CID_IN_URL = re.compile(r"/channel/(UC[\w-]{22})")
MAX_ROWS = 5000


@dataclass
class Row:
    id: str
    name: str


class InvalidImport(ValueError):
    pass


def parse_subscriptions(data: bytes) -> list[Row]:
    text = data.decode("utf-8-sig", errors="replace")
    rows: dict[str, Row] = {}
    for cells in csv.reader(io.StringIO(text)):
        cells = [c.strip() for c in cells]
        cid = next((c for c in cells if is_channel_id(c)), None)
        if cid is None:
            m = next((m for c in cells if (m := _CID_IN_URL.search(c))), None)
            cid = m.group(1) if m else None
        if cid is None:
            continue  # header or junk
        titles = [c for c in cells if c and c != cid and not c.lower().startswith("http")]
        name = titles[-1] if titles else cid
        rows.setdefault(cid, Row(cid, name[:200]))
        if len(rows) > MAX_ROWS:
            raise InvalidImport(f"More than {MAX_ROWS} channels in one file")
    if not rows:
        raise InvalidImport(
            "No channels found. Expected Google Takeout's YouTube subscriptions.csv."
        )
    return list(rows.values())
