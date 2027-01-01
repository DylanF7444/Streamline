"""Daily phone upload files carry the same publications as separate object files."""

import base64
import gzip
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.sync.v2.contracts import StreamIdentity
from personal_hub.sync.v2.engine import IncrementalSyncEngine
from personal_hub.sync.v2.envelope import ObjectCodec
from personal_hub.sync.v2.uploads import UPLOAD_STATE, encode_member, parse_member
from personal_hub.tasks.contracts import HubTask

PHONE = "b" * 32
COLLECTIONS = frozenset({"tasks", "activity"})


@pytest.fixture
def setup(tmp_path):
    with (
        build_hub_container(HubSettings(data_dir=tmp_path / "pc")) as pc,
        build_hub_container(HubSettings(data_dir=tmp_path / "phone")) as phone,
    ):
        yield Setup(pc.controller, phone.controller, tmp_path)


class Setup:
    """The second hub stands in for a phone writer; its separate files are bundled."""

    def __init__(self, pc, phone, root, passphrase=None):
        self.pc, self.phone, self.root, self.codec = pc, phone, root, ObjectCodec(passphrase)
        self.private, self.uploads = root / "private", root / "shared/phone-uploads"
        self.sent = set()

    def engine(self, hub, root, incarnation, **options):
        identity = StreamIdentity(
            profile_id="synthetic",
            device_id=hub.sync_service.device_id(),
            incarnation_id=incarnation,
            collection="tasks",
        )
        return IncrementalSyncEngine(
            hub,
            root,
            identity,
            self.codec,
            collections=options.pop("collections", COLLECTIONS),
            allowed=options.pop("allowed", lambda: True),
            **options,
        )

    def write(self, title):
        """Add one task on the phone and return its publications as one member."""
        self.phone.task_repository.add(HubTask(title=title))
        self.engine(self.phone, self.private, PHONE).run()
        entries = []
        for kind in ("registry", "objects"):
            for path in sorted((self.private / kind).glob("*/*.object")):
                content = path.read_bytes()
                if kind == "objects" and path.stem in self.sent:
                    continue
                self.sent.add(path.stem)
                value = json.loads(self.codec.decode(content))
                index = value.get("format") == "personal-hub-sync-next-v2"
                entries.append(("next" if index else kind, path.stem, content))
        return encode_member(entries)

    def upload(self, day, *members, mode="ab"):
        self.uploads.mkdir(parents=True, exist_ok=True)
        target = self.uploads / f"phone-{day}-{PHONE}.phub"
        with target.open(mode) as stream:
            stream.write(b"".join(members))
        return target

    def receive(self, **options):
        return self.engine(
            self.pc, self.root / "shared/v2", "a" * 32, uploads=self.uploads, **options
        ).run()

    def titles(self):
        return sorted(task.title for task in self.pc.task_repository.list())


def test_a_growing_daily_file_continues_where_the_pc_stopped(setup):
    setup.upload("2027-01-01", setup.write("one"), setup.write("two"))
    result = setup.receive()
    assert setup.titles() == ["one", "two"] and not result.waiting
    assert result.phone_uploads == {
        "day": "2027-01-01",
        "updated_at": result.phone_uploads["updated_at"],
        "files": 1,
        "incomplete": False,
        "missing_earlier": False,
    }
    setup.upload("2027-01-01", setup.write("three"))
    setup.upload("2027-01-02", setup.write("four"))
    setup.receive()
    assert setup.titles() == ["four", "one", "three", "two"]
    # No phone object is ever copied into the folder both devices used to scan.
    names = {path.stem for path in (setup.root / "shared/v2/objects").glob("*/*.object")}
    assert not names & setup.sent


def test_finished_files_are_not_read_again(setup, monkeypatch):
    setup.upload("2027-01-01", setup.write("one"))
    setup.receive()
    from personal_hub.sync.v2.uploads import PhoneUploads

    reads = []
    original = PhoneUploads._read
    monkeypatch.setattr(
        PhoneUploads, "_read", lambda self, name: reads.append(name) or original(self, name)
    )
    setup.receive()
    assert reads == []
    setup.upload("2027-01-02", setup.write("two"))
    setup.receive()
    assert [name[6:16] for name in reads] == ["2027-01-02"]


def test_a_missing_day_is_reported_and_then_filled(setup):
    first, second, third = (setup.write(title) for title in ("one", "two", "three"))
    setup.upload("2027-01-01", first)
    setup.upload("2027-01-03", third)
    # A later file still names its writer, as every file the phone starts does.
    result = setup.receive()
    assert setup.titles() == ["one"]
    assert result.phone_uploads["missing_earlier"] and not result.waiting
    setup.upload("2027-01-02", second)
    assert setup.receive().pending  # The third day is wanted now; continue at once.
    result = setup.receive()
    assert setup.titles() == ["one", "three", "two"]
    assert not result.pending and not result.phone_uploads["missing_earlier"]


@pytest.mark.parametrize("damage", ["cut", "flip", "junk"])
def test_an_unfinished_or_damaged_tail_keeps_the_valid_part(setup, damage):
    first, second = setup.write("one"), setup.write("two")
    broken = {
        "cut": second[:-20],
        "flip": second[:40] + bytes([second[40] ^ 255]) + second[41:],
        "junk": b"not gzip",
    }[damage]
    setup.upload("2027-01-01", first, broken)
    assert setup.receive().phone_uploads["incomplete"]
    assert setup.titles() == ["one"]
    setup.upload("2027-01-01", first, second, mode="wb")
    assert not setup.receive().phone_uploads["incomplete"]
    assert setup.titles() == ["one", "two"]


def test_a_collection_turned_on_later_reads_its_stored_days(setup):
    setup.upload("2027-01-01", setup.write("one"))
    result = setup.receive(collections=frozenset({"activity"}))
    assert setup.titles() == [] and not result.phone_uploads["missing_earlier"]
    assert setup.receive() and setup.titles() == ["one"]


def test_unrelated_names_are_ignored_and_pausing_reads_nothing(setup):
    target = setup.upload("2027-01-01", setup.write("one"))
    target.rename(target.with_name(target.stem + " (1).phub"))
    assert setup.receive().phone_uploads is None and setup.titles() == []
    from personal_hub.sync.v2.transport import SyncPaused

    with pytest.raises(SyncPaused):
        setup.receive(allowed=lambda: False)


def test_a_protected_daily_file(tmp_path):
    with (
        build_hub_container(HubSettings(data_dir=tmp_path / "pc")) as pc,
        build_hub_container(HubSettings(data_dir=tmp_path / "phone")) as phone,
    ):
        setup = Setup(pc.controller, phone.controller, tmp_path, "synthetic upload passphrase")
        target = setup.upload("2027-01-01", setup.write("private title"))
        assert b"private title" not in gzip.decompress(target.read_bytes())
        setup.receive()
        assert setup.titles() == ["private title"]


def test_state_survives_damaged_settings(setup):
    setup.upload("2027-01-01", setup.write("one"))
    setup.pc.settings_repository.set(UPLOAD_STATE, {"phone-x": 5, "junk": {"rest": 3}})
    setup.receive()
    assert setup.titles() == ["one"]
    assert list(setup.pc.settings_repository.get(UPLOAD_STATE)) == [
        f"phone-2027-01-01-{PHONE}.phub"
    ]


def test_shared_fixture_matches_the_phone_writer():
    fixture = json.loads(
        (Path(__file__).parents[1] / "contracts/phone-upload-v1.fixture.json").read_text("utf-8")
    )
    entries = [
        (entry["kind"], entry["object_id"], entry["envelope"].encode())
        for entry in fixture["entries"]
    ]
    member = encode_member(entries)
    assert gzip.decompress(member).decode() == fixture["text"]
    assert list(parse_member(gzip.decompress(base64.b64decode(fixture["member"])))) == entries


def test_the_desktop_reads_the_folder_beside_its_own(tmp_path):
    """Through the real runtime: endpoint discovery, progress and the saved state."""
    stamp = datetime(2027, 1, 1, 9, tzinfo=UTC)
    with (
        build_hub_container(HubSettings(data_dir=tmp_path / "pc")) as pc,
        build_hub_container(HubSettings(data_dir=tmp_path / "phone")) as phone,
    ):
        hub = pc.controller
        hub.configure_sync(tmp_path / "shared")
        hub.set_sync_passphrase_required(False)
        hub.sync_now(now=stamp)
        hub.upgrade_incremental_sync()
        for _ in range(16):
            hub.sync_now(now=stamp)
        setup = Setup(hub, phone.controller, tmp_path)
        profile = hub.settings_repository.get("sync.profile_id")
        original = setup.engine

        def engine(source, root, incarnation, **options):
            value = original(source, root, incarnation, **options)
            value.identity = value.identity.model_copy(update={"profile_id": profile})
            return value

        setup.engine = engine
        setup.upload("2027-01-01", setup.write("from the phone"))
        for _ in range(3):
            hub.sync_now(now=stamp)
        assert setup.titles() == ["from the phone"]
        progress = hub.settings_repository.get("sync.v2.progress")
        assert progress["phone_uploads"]["day"] == "2027-01-01"
        assert not progress["waiting_channels"]
