"""Keep offscreen UI cases isolated and use the real Windows UI font when available."""

import gc
import os
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtGui import QFontDatabase

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(autouse=True)
def fake_foreground_usage(monkeypatch):
    """UI tests must never sample the developer's real foreground desktop."""
    from personal_hub.screen_time.collector import Observation, WindowsObserver

    monkeypatch.setattr(WindowsObserver, "sample", lambda self: Observation(None))
    monkeypatch.setattr(WindowsObserver, "watch", lambda self, changed: None)
    from personal_hub.playback.collector import WindowsMediaObserver

    async def no_media(self):
        return ()

    monkeypatch.setattr(WindowsMediaObserver, "sample", no_media)
    from personal_hub.ui.desktop import usage_icons

    # Nor may icons depend on the programs installed on the machine.
    monkeypatch.setattr(usage_icons, "registered_executable", lambda app: None)


@pytest.fixture(autouse=True)
def allow_motion(qapp, monkeypatch):
    """Motion is process-wide, and must not follow the machine that runs the tests."""
    from personal_hub.ui.desktop import application, motion

    monkeypatch.setattr(application, "system_allows_motion", lambda: True)
    yield
    motion.MOTION.settle()
    motion.MOTION.set_reduced(False)
    motion.MOTION.set_system_reduced(False)


@pytest.fixture(autouse=True)
def isolate_ui_surfaces(qapp, monkeypatch):
    from personal_hub import lifecycle

    acquire = lifecycle.acquire_single_instance
    test_mutex = "PersonalHub.UiTest." + uuid4().hex

    def acquire_test_instance(settings=None, *, name=None, mutex_name=None, lock_path=None):
        # Exercise the real lock without competing with a user's running Hub.
        # Explicit identity tests retain their explicitly selected namespace.
        return acquire(
            settings,
            name=name,
            mutex_name=mutex_name if name is not None or mutex_name is not None else test_mutex,
            lock_path=lock_path,
        )

    monkeypatch.setattr(lifecycle, "acquire_single_instance", acquire_test_instance)
    if sys.platform == "win32" and os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        font = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "segoeui.ttf"
        if font.is_file() and not qapp.property("hub_test_font_loaded"):
            QFontDatabase.addApplicationFont(str(font))
            qapp.setProperty("hub_test_font_loaded", True)
    yield
    # All UI windows in this suite are function-scoped. Release their native
    # widgets as well as Python cycles before the next case applies a stylesheet;
    # otherwise old hidden windows are repeatedly polished and slow later tests.
    for widget in qapp.topLevelWidgets():
        widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qapp.processEvents()
    gc.collect()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
