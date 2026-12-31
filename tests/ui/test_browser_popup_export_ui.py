"""The unpacked browser popup must include its new local stylesheet."""

import json

import pytest
from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox

from personal_hub.ui.desktop.main_window import create_main_window

pytestmark = pytest.mark.ui


def test_browser_setup_exports_popup_styles_without_registration(qtbot, monkeypatch, tmp_path):
    window = create_main_window(close_to_tray=False)
    qtbot.addWidget(window)
    panel = window.screen_time_page.browser
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: str(tmp_path))
    monkeypatch.setattr(QMessageBox, "information", lambda *args: None)
    monkeypatch.setattr(QDialog, "exec", lambda *args: QDialog.DialogCode.Rejected)
    panel.setup_extension()
    target = tmp_path / "PersonalHubBrowserTime"
    assert (target / "popup.css").is_file()
    assert 'href="popup.css"' in (target / "popup.html").read_text(encoding="utf-8")
    manifest = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["permissions"] == ["storage", "alarms", "favicon"]
    assert manifest["optional_permissions"] == ["tabs", "nativeMessaging"]
    assert manifest["incognito"] == "not_allowed"
