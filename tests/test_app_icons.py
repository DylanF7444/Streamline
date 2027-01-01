import base64
import sys
from types import SimpleNamespace

import pytest

from personal_hub import app_icons
from personal_hub.app_icons import AppIconStore, registered_executable
from personal_hub.bootstrap import build_hub_container
from personal_hub.config import HubSettings
from personal_hub.screen_time.names import friendly_name

PIXELS = bytes(range(256)) * 16


@pytest.mark.parametrize(
    ("identity", "name"),
    [
        ("brave.exe", "Brave"),
        ("BRAVE.EXE", "Brave"),
        ("code.exe", "Visual Studio Code"),
        ("explorer.exe", "File Explorer"),
        ("editor.exe", "Editor"),
        # Without a phone label, a package has no reliable readable form.
        ("com.example.unknown", "com.example.unknown"),
    ],
)
def test_app_names_are_readable(identity, name):
    assert friendly_name(identity) == name


def test_website_names_only_lose_a_leading_www():
    assert friendly_name("www.youtube.com", website=True) == "youtube.com"
    assert friendly_name("docs.www.example.com", website=True) == "docs.www.example.com"
    assert friendly_name("brave.exe", website=True) == "brave.exe"


def test_app_icons_are_stored_under_hashed_names_and_cleared(tmp_path):
    store = AppIconStore(tmp_path)
    store.save("Brave.exe", base64.b64encode(PIXELS).decode())
    assert store.read("brave.exe") == PIXELS
    files = list((tmp_path / "app-icons").iterdir())
    assert len(files) == 1 and "brave" not in files[0].name
    with pytest.raises(ValueError):
        store.save("brave.exe", base64.b64encode(b"short").decode())
    store.clear()
    assert store.read("brave.exe") is None


def test_restoring_a_backup_clears_saved_app_icons(tmp_path):
    root = build_hub_container(HubSettings(data_dir=tmp_path / "hub"))
    try:
        backup = root.controller.backup_database()
        store = AppIconStore(root.controller.settings.data_dir)
        store.save("brave.exe", base64.b64encode(PIXELS).decode())
        root.controller.restore_database(backup)
        assert store.read("brave.exe") is None
    finally:
        root.close()


@pytest.mark.parametrize("app", ["", "brave", "..\\x.exe", "a/b.exe", "C:\\x.exe", "x.exe\n"])
def test_only_a_plain_executable_name_is_looked_up(app):
    assert registered_executable(app) is None


def test_lookup_accepts_drive_paths_only(monkeypatch):
    paths = {}

    def query(root, key):
        try:
            return paths[key.rpartition("\\")[2]]
        except KeyError:
            raise OSError from None

    monkeypatch.setitem(
        sys.modules,
        "winreg",
        SimpleNamespace(HKEY_CURRENT_USER=1, HKEY_LOCAL_MACHINE=2, QueryValue=query),
    )
    monkeypatch.setattr(app_icons.os, "environ", {})
    paths["good.exe"] = '"C:\\Apps\\Good.exe"'
    paths["share.exe"] = "\\\\server\\apps\\share.exe"
    paths["other.exe"] = "C:\\Apps\\launcher.exe"
    assert registered_executable("good.exe") == "C:\\Apps\\Good.exe"
    assert registered_executable("share.exe") is None
    assert registered_executable("other.exe") is None
    assert registered_executable("missing.exe") is None
