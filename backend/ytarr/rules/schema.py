"""The condition tree a cleanup rule is made of, and the properties it can test.

A tree is a group ``{"type": "group", "match": "all"|"any", "items": [...]}`` whose items are
conditions ``{"type": "cond", "prop": "age_days", "op": "gt", "value": 30}`` or nested groups.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from ytarr.services.filters import InvalidPattern, validate_pattern

MAX_DEPTH = 4
PropType = Literal["number", "text", "bool", "channel"]


@dataclass(frozen=True)
class Prop:
    id: str
    label: str
    type: PropType
    unit: str = ""
    help: str = ""
    group: str = "Video"


PROPS: dict[str, Prop] = {
    p.id: p
    for p in (
        Prop("age_days", "Age", "number", "days", "Days since the video was published."),
        Prop("downloaded_days", "Days since download", "number", "days"),
        Prop("duration_min", "Duration", "number", "minutes"),
        Prop("size_mb", "File size", "number", "MB"),
        Prop(
            "rank",
            "Position in channel",
            "number",
            "",
            "1 is the channel's newest downloaded video. 'More than 10' keeps the newest 10.",
            group="Library",
        ),
        Prop(
            "channel_size_gb",
            "Channel size on disk",
            "number",
            "GB",
            "Checked oldest video first, counting the ones already picked as gone, so "
            "'more than 50' removes old videos until the channel is under 50 GB.",
            group="Library",
        ),
        Prop(
            "disk_free_gb",
            "Free disk space",
            "number",
            "GB",
            "Checked oldest video first across all channels in scope, counting the ones "
            "already picked as gone, so 'less than 100' frees space until 100 GB is free.",
            group="Library",
        ),
        Prop("title", "Title", "text", "", "Text tests ignore case."),
        Prop("channel", "Channel", "channel"),
        Prop("is_short", "Is a Short", "bool"),
        Prop("is_live", "Is a livestream", "bool"),
        Prop(
            "plex_watched",
            "Watched in Plex",
            "bool",
            "",
            "From the Plex owner's account. Videos Plex hasn't scanned yet never match.",
            group="Plex",
        ),
        Prop(
            "plex_views",
            "Plex play count",
            "number",
            "plays",
            "Completed plays by the Plex owner. Videos Plex hasn't scanned yet never match.",
            group="Plex",
        ),
        Prop(
            "plex_watched_days",
            "Days since watched in Plex",
            "number",
            "days",
            "Days since the Plex owner last finished it. Never-watched videos don't match; "
            "combine with 'Watched in Plex is false' to catch those.",
            group="Plex",
        ),
    )
}

OPS: dict[str, dict[str, str]] = {
    "number": {
        "gt": "is more than",
        "gte": "is at least",
        "lt": "is less than",
        "lte": "is at most",
        "eq": "equals",
    },
    "text": {
        "contains": "contains",
        "not_contains": "doesn't contain",
        "matches": "matches regex",
        "not_matches": "doesn't match regex",
    },
    "bool": {"is": "is"},
    "channel": {"in": "is one of", "not_in": "is not one of"},
}


def catalog() -> dict[str, Any]:
    """What the rule builder offers: properties and the operators for each type."""
    return {"properties": [asdict(p) for p in PROPS.values()], "operators": OPS}


class Cond(BaseModel):
    type: Literal["cond"] = "cond"
    prop: str
    op: str
    value: Any = None

    @model_validator(mode="after")
    def _check(self) -> Cond:
        p = PROPS.get(self.prop)
        if p is None:
            raise ValueError(f"unknown property {self.prop!r}")
        if self.op not in OPS[p.type]:
            raise ValueError(f"{p.label}: operator {self.op!r} doesn't apply")
        v = self.value
        if p.type == "number":
            if isinstance(v, bool) or not isinstance(v, int | float):
                raise ValueError(f"{p.label}: enter a number")
            if v < 0:
                raise ValueError(f"{p.label}: must not be negative")
        elif p.type == "text":
            if not isinstance(v, str) or not v:
                raise ValueError(f"{p.label}: enter some text")
            if self.op in ("matches", "not_matches"):
                try:
                    validate_pattern(v)
                except InvalidPattern as e:
                    raise ValueError(str(e)) from e
        elif p.type == "bool":
            if not isinstance(v, bool):
                raise ValueError(f"{p.label}: choose yes or no")
        elif not (isinstance(v, list) and v and all(isinstance(x, str) for x in v)):
            raise ValueError(f"{p.label}: pick at least one channel")
        return self


class Group(BaseModel):
    type: Literal["group"] = "group"
    match: Literal["all", "any"] = "all"
    items: list[Annotated[Cond | Group, Field(discriminator="type")]] = Field(
        min_length=1, max_length=50
    )


def depth(g: Group) -> int:
    return 1 + max((depth(i) for i in g.items if isinstance(i, Group)), default=0)


class RuleIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    enabled: bool = True
    dry_run: bool = True
    channel_ids: list[str] = Field(default_factory=list, max_length=1000)
    grace_days: int = Field(7, ge=0, le=365)
    conditions: Group

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("name is required")
        return v

    @field_validator("conditions")
    @classmethod
    def _depth(cls, g: Group) -> Group:
        if depth(g) > MAX_DEPTH:
            raise ValueError(f"groups can nest at most {MAX_DEPTH} deep")
        return g
