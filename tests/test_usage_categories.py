"""Offline category resolution, legacy settings, and durable private overrides."""

import json
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from personal_hub.bootstrap import build_hub_container
from personal_hub.browser_time.contracts import BrowserTimeSettings
from personal_hub.config import HubSettings
from personal_hub.screen_time.categories import default_category, usage_label
from personal_hub.screen_time.contracts import AppRule, ScreenTimeSettings


@pytest.mark.parametrize(
    "identity,website,expected",
    [
        ("CODE.EXE", False, "Development"),
        ("chrome.exe", False, "Browsers"),
        ("winword.exe", False, "Productivity"),
        ("discord.exe", False, "Communication"),
        ("spotify.exe", False, "Entertainment"),
        ("steam.exe", False, "Games"),
        ("explorer.exe", False, "Utilities"),
        ("unknown.exe", False, "Uncategorized"),
        ("github.com", True, "Development"),
        ("MUSIC.YOUTUBE.COM.", True, "Entertainment"),
        ("en.wikipedia.org", True, "Education"),
        ("mail.google.com", True, "Communication"),
        ("docs.google.com", True, "Productivity"),
        ("www.reuters.com", True, "News & reading"),
        ("www.amazon.com", True, "Shopping"),
        ("old.reddit.com", True, "Social"),
        ("notgithub.com", True, "Uncategorized"),
        ("github.com.evil.org", True, "Uncategorized"),
        ("example.com", True, "Uncategorized"),
    ],
)
def test_local_category_defaults(identity, website, expected):
    assert default_category(identity, website=website) == expected


def test_exact_overrides_aliases_and_explicit_uncategorized():
    rules = {
        "github.com": AppRule(name="Work", category="Uncategorized"),
        "docs.github.com": AppRule(name="Docs", category="Reference"),
    }
    assert usage_label("github.com", rules, website=True) == ("Work", "Uncategorized")
    assert usage_label("docs.github.com", rules, website=True) == ("Docs", "Reference")
    assert usage_label("api.github.com", rules, website=True) == ("api.github.com", "Development")
    assert usage_label("code.exe", {"code.exe": AppRule(name="Editor")}) == (
        "Editor",
        "Development",
    )


@pytest.mark.parametrize("category", ["", "   ", "a" * 65, "Work\nsecret", "Work\x7f"])
def test_reject_invalid_categories(category):
    with pytest.raises(ValidationError):
        AppRule(category=category)


def test_legacy_settings_and_automatic_category_round_trip():
    apps = ScreenTimeSettings.model_validate(
        {"rules": {"CODE.EXE": {"name": "Editor", "category": "Writing"}}}
    )
    assert usage_label("code.exe", apps.rules) == ("Editor", "Writing")
    apps.rules["code.exe"] = apps.rules["code.exe"].model_copy(update={"category": None})
    restored = ScreenTimeSettings.model_validate_json(apps.model_dump_json())
    assert usage_label("code.exe", restored.rules) == ("Editor", "Development")
    sites = BrowserTimeSettings(rules={"GITHUB.COM.": {"category": "  Work  "}})
    assert usage_label("github.com", sites.rules, website=True) == ("github.com", "Work")


def test_category_overrides_survive_restart_backup_export_and_stay_out_of_sync(tmp_path):
    settings = HubSettings(data_dir=tmp_path / "hub")
    with build_hub_container(settings) as container:
        hub = container.controller
        for key in ("screen_time.settings", "browser_time.settings"):
            identity = "code.exe" if key.startswith("screen") else "github.com"
            hub.settings_repository.set(
                key,
                {"rules": {identity: {"name": "Private alias", "category": "Private category"}}},
            )
        backup = hub.backup_database(tmp_path / "categories.db")
        hub.export_local_data(tmp_path / "export.json")
        exported = json.loads((tmp_path / "export.json").read_text())
        assert "Private category" in json.dumps(exported)
        snapshot = hub._build_sync_snapshot(now=datetime(2026, 11, 22, tzinfo=UTC))
        assert "Private category" not in snapshot.model_dump_json()
        hub.settings_repository.set("screen_time.settings", {})
        hub.restore_database(backup)
    with build_hub_container(settings) as container:
        for key in ("screen_time.settings", "browser_time.settings"):
            assert "Private category" in json.dumps(container.settings_repository.get(key))
