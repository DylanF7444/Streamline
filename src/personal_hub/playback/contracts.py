"""Portable bounded playing intervals shared by Windows and Android."""

import unicodedata
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_PLAYBACK_RECORDS = 100_000


def label(value):
    if not isinstance(value, str):
        raise ValueError("Media labels must be text")
    return " ".join(
        "".join(c for c in value if not unicodedata.category(c).startswith("C")).split()
    )


class PlaybackInterval(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    session_id: UUID = Field(default_factory=uuid4)
    device_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
    platform: Literal["windows", "android"]
    app: str = Field(min_length=1, max_length=255)
    title: str = Field(min_length=1, max_length=512)
    artist: str = Field(default="", max_length=512)
    album: str = Field(default="", max_length=512)
    media_kind: Literal["music", "video", "unknown"] = "unknown"
    start: datetime
    end: datetime

    _labels = field_validator("title", "artist", "album", mode="before")(label)

    @field_validator("app")
    @classmethod
    def safe_app(cls, value):
        if any(c in value for c in "\\/\r\n\x00") or any(ord(c) < 32 for c in value):
            raise ValueError("Store an app identifier, never a path")
        return value

    @field_validator("start", "end")
    @classmethod
    def utc(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Playback timestamps require UTC offsets")
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def duration_bound(self):
        if not 0 < (self.end - self.start).total_seconds() <= 600:
            raise ValueError("Observed intervals must be positive and at most ten minutes")
        return self


class PlaybackSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    enabled: bool = False
    retention_days: int = Field(default=30, ge=1, le=365)
    excluded_apps: tuple[str, ...] = Field(default=(), max_length=100)

    @field_validator("excluded_apps")
    @classmethod
    def exclusions(cls, values):
        if any(not v or len(v) > 255 or any(c in v for c in "\\/\r\n\x00") for v in values):
            raise ValueError("Use exact app identifiers")
        return tuple(dict.fromkeys(v.casefold() for v in values))
