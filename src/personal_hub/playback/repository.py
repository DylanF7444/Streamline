"""Native playback storage, clipped summaries, and durable shared deletion."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select

from personal_hub.playback.contracts import MAX_PLAYBACK_RECORDS, PlaybackInterval
from personal_hub.screen_time.repository import bounds
from personal_hub.storage.database import HubHistorySyncRow, HubPlaybackRow


class PlaybackRepository:
    def __init__(self, database):
        self.database = database

    def save(self, record):
        record = PlaybackInterval.model_validate(record.model_dump())
        from personal_hub.sync.history import track_local_usage

        with self.database.session() as session:
            meta = track_local_usage(session, "media_usage", record.session_id)
            if meta.deleted:
                return False
            if meta.origin != record.device_id:
                raise ValueError("Local playback must retain its original device")
            row = session.get(HubPlaybackRow, str(record.session_id))
            if row is not None:
                old = PlaybackInterval.model_validate_json(row.payload_json)
                if (
                    old.model_dump(exclude={"end"}) != record.model_dump(exclude={"end"})
                    or record.end < old.end
                ):
                    raise ValueError("Playback interval identity cannot change")
            elif (
                session.scalar(select(func.count()).select_from(HubPlaybackRow)) or 0
            ) >= MAX_PLAYBACK_RECORDS:
                raise ValueError("Playback history reached its local record limit")
            else:
                row = HubPlaybackRow(session_id=str(record.session_id))
                session.add(row)
            row.start, row.end = record.start.replace(tzinfo=None), record.end.replace(tzinfo=None)
            row.device_id, row.app = record.device_id, record.app
            row.payload_json = record.model_dump_json()
        return True

    @staticmethod
    def predicates(start=None, end=None, timezone="UTC", *, device=None, search=""):
        conditions = []
        if start is not None and end is not None:
            lower, upper = bounds(start, end, timezone)
            conditions += [
                HubPlaybackRow.end > lower.replace(tzinfo=None),
                HubPlaybackRow.start < upper.replace(tzinfo=None),
            ]
        if device:
            conditions.append(HubPlaybackRow.device_id == device)
        if len(search) > 200:
            raise ValueError("Playback search is too long")
        if search.strip():
            # Search normalized labels in JSON with an escaped literal pattern.
            term = (
                "%"
                + search.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                + "%"
            )
            fields = [
                func.json_extract(HubPlaybackRow.payload_json, "$." + name).ilike(term, escape="\\")
                for name in ("title", "artist", "album", "app")
            ]
            conditions.append(fields[0] | fields[1] | fields[2] | fields[3])
        return conditions

    def records(
        self, start=None, end=None, timezone="UTC", *, device=None, search="", limit=100, offset=0
    ):
        if not 1 <= limit <= 10000 or not 0 <= offset <= MAX_PLAYBACK_RECORDS:
            raise ValueError("Invalid playback page")
        with self.database.session() as session:
            return tuple(
                PlaybackInterval.model_validate_json(row.payload_json)
                for row in session.scalars(
                    select(HubPlaybackRow)
                    .where(*self.predicates(start, end, timezone, device=device, search=search))
                    .order_by(HubPlaybackRow.start.desc(), HubPlaybackRow.session_id)
                    .limit(limit)
                    .offset(offset)
                )
            )

    def summary(self, start, end, timezone, *, device=None, search=""):
        lower, upper = bounds(start, end, timezone)
        seconds = (
            func.julianday(func.min(HubPlaybackRow.end, upper.replace(tzinfo=None)))
            - func.julianday(func.max(HubPlaybackRow.start, lower.replace(tzinfo=None)))
        ) * 86400
        artist = func.json_extract(HubPlaybackRow.payload_json, "$.artist")
        title = func.json_extract(HubPlaybackRow.payload_json, "$.title")
        with self.database.session() as session:
            rows = session.execute(
                select(
                    HubPlaybackRow.device_id,
                    HubPlaybackRow.app,
                    artist,
                    title,
                    func.sum(seconds),
                    func.count(),
                )
                .where(*self.predicates(start, end, timezone, device=device, search=search))
                .group_by(HubPlaybackRow.device_id, HubPlaybackRow.app, artist, title)
            ).all()
        return tuple(
            (d, app, a, t, max(0, round(s or 0)), n)
            for d, app, a, t, s, n in sorted(rows, key=lambda r: (-r[4], r[0], r[1], r[2], r[3]))
        )

    def devices(self):
        with self.database.session() as session:
            return tuple(
                session.scalars(
                    select(HubPlaybackRow.device_id).distinct().order_by(HubPlaybackRow.device_id)
                )
            )

    def delete_range(self, start, end, timezone, *, preview=False, device=None):
        from personal_hub.sync.history import identity

        with self.database.session() as session:
            rows = session.scalars(
                select(HubPlaybackRow).where(*self.predicates(start, end, timezone, device=device))
            ).all()
            if not preview:
                now = datetime.now(UTC).replace(tzinfo=None)
                for row in rows:
                    meta = session.get(
                        HubHistorySyncRow,
                        ("media_usage", identity("media_usage", [row.session_id])),
                    )
                    if meta:
                        meta.deleted, meta.updated_at = (
                            True,
                            max(now, meta.updated_at + timedelta(microseconds=1)),
                        )
                    session.delete(row)
            return len(rows)

    def cleanup(self, days, now=None):
        threshold = (now or datetime.now(UTC)) - timedelta(days=days)
        with self.database.session() as session:
            # Expiration is a local storage policy; sync export creates native tombstones.
            return session.execute(
                delete(HubPlaybackRow).where(HubPlaybackRow.end < threshold.replace(tzinfo=None))
            ).rowcount
