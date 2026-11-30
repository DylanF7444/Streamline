"""Strict, bounded location transfer contracts. Coordinates never enter diagnostics."""

from datetime import UTC, datetime
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator


class LocationSample(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    record_id: UUID
    session_id: UUID
    recorded_at: datetime
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    accuracy_m: float = Field(ge=0, le=10000)
    timezone: str = Field(min_length=1, max_length=100)
    provider: Literal["gps", "network", "fused"] = "gps"
    mocked: bool = False

    @field_validator("recorded_at")
    @classmethod
    def timestamp(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("location timestamps require an offset")
        if not 2000 <= value.year <= 2100:
            raise ValueError("location timestamp outside supported range")
        value = value.astimezone(UTC)
        if not 2000 <= value.year <= 2100:
            raise ValueError("location timestamp outside supported range")
        return value

    @field_validator("timezone")
    @classmethod
    def zone(cls, value):
        try:
            ZoneInfo(value)
        except (ValueError, KeyError) as error:
            raise ValueError("invalid reporting timezone") from error
        return value


class LocationBatch(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    format: Literal["personal-hub-locations-v1"] = "personal-hub-locations-v1"
    source_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
    records: tuple[LocationSample, ...] = Field(max_length=1000)
