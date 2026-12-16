"""Read-only observed-playing time at a replay cursor, separated by device."""

from sqlalchemy import func, select

from personal_hub.logging.replay import ReplayItem, StatDefinition, utc
from personal_hub.playback.contracts import PlaybackInterval
from personal_hub.screen_time.repository import bounds
from personal_hub.storage.database import HubPlaybackRow


class PlaybackStatProvider:
    def __init__(self, repository, day, timezone, device):
        self.repository, self.device = repository, device
        self.lower, self.upper = bounds(day, day, timezone)
        self.definition = StatDefinition(
            "playback:" + device,
            "Observed playing time",
            "seconds",
            "playback",
            "Media sessions",
            device,
            "Observed playing intervals; apps and devices may overlap",
            "interval_overlap",
            "Device-local collection or separately shared history",
            "Recorded" if self.count() else "No records",
        )

    def predicates(self):
        return (
            HubPlaybackRow.device_id == self.device,
            HubPlaybackRow.end > self.lower.replace(tzinfo=None),
            HubPlaybackRow.start < self.upper.replace(tzinfo=None),
        )

    def count(self):
        with self.repository.database.session() as session:
            return (
                session.scalar(
                    select(func.count()).select_from(HubPlaybackRow).where(*self.predicates())
                )
                or 0
            )

    def through(self, cursor):
        cursor = min(self.upper, max(self.lower, utc(cursor)))
        seconds = (
            func.julianday(func.min(HubPlaybackRow.end, cursor.replace(tzinfo=None)))
            - func.julianday(func.max(HubPlaybackRow.start, self.lower.replace(tzinfo=None)))
        ) * 86400
        with self.repository.database.session() as session:
            value = session.scalar(
                select(func.sum(seconds)).where(
                    *self.predicates(), HubPlaybackRow.start < cursor.replace(tzinfo=None)
                )
            )
        return max(0, round(value or 0))

    def items(self, limit):
        with self.repository.database.session() as session:
            records = [
                PlaybackInterval.model_validate_json(row.payload_json)
                for row in session.scalars(
                    select(HubPlaybackRow)
                    .where(*self.predicates())
                    .order_by(HubPlaybackRow.start, HubPlaybackRow.session_id)
                    .limit(limit)
                )
            ]
        return tuple(
            ReplayItem(
                "playback:" + str(r.session_id),
                "playback",
                "playback",
                r.platform + " media session",
                r.device_id,
                r.title + (" · " + r.artist if r.artist else ""),
                max(self.lower, r.start),
                min(self.upper, r.end),
                "Observed interval",
                "Listening history",
                str(r.session_id),
                r.app + " · Observed playing state; audibility is unknown.",
            )
            for r in records
        )
