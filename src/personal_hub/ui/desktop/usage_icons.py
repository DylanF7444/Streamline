"""Local application icons, cached website favicons and generated fallbacks."""

from __future__ import annotations

import base64
import hashlib
import ntpath
import time
from collections import OrderedDict

from PySide6.QtCore import QFileInfo, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QFileIconProvider

from personal_hub.app_icons import registered_executable

_COLORS = ("#427a72", "#526b9a", "#9a6849", "#80649a", "#4c7c92", "#92734a")


def _monogram(value: str, *, circle: bool) -> QIcon:
    digest = hashlib.blake2s(value.casefold().encode("utf-8"), digest_size=2).digest()
    color = QColor(_COLORS[int.from_bytes(digest, "big") % len(_COLORS)])
    pixmap = QPixmap(32, 32)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    shape = QRectF(1, 1, 30, 30)
    if circle:
        painter.drawEllipse(shape)
    else:
        painter.drawRoundedRect(shape, 7, 7)
    painter.setPen(QColor("#ffffff"))
    font = QFont(painter.font())
    font.setBold(True)
    font.setPixelSize(13)
    painter.setFont(font)
    painter.drawText(shape, Qt.AlignmentFlag.AlignCenter, value[:2].upper())
    painter.end()
    return QIcon(pixmap)


class UsageIconCache:
    """Keep a bounded, in-memory icon cache; never fetch icons over the network."""

    def __init__(self) -> None:
        self._file_provider = QFileIconProvider()
        self._apps: OrderedDict[str, tuple[QIcon, bool]] = OrderedDict()
        self._sites: OrderedDict[str, QIcon] = OrderedDict()
        self._phones: OrderedDict[str, tuple[int, QIcon]] = OrderedDict()
        self.app_store = None
        self.site_store = None
        self.phone_store = None
        self.find_executable = registered_executable
        self._site_stamps: dict[str, int | None] = {}

    @staticmethod
    def _remember(cache: OrderedDict, key: str, value, limit: int) -> None:
        cache.pop(key, None)
        cache[key] = value
        while len(cache) > limit:
            cache.popitem(last=False)

    def application_icon(
        self, app: str, executable_path: str | None = None, *, source_ids=()
    ) -> QIcon:
        if self.phone_store:
            for source in source_ids:
                try:
                    phone_key = self.phone_store.key(source, app)
                except ValueError:
                    continue
                stamp = self.phone_store.signature(phone_key)
                if stamp is None:
                    self._phones.pop(phone_key, None)
                    continue
                cached_phone = self._phones.get(phone_key)
                if cached_phone is not None and cached_phone[0] == stamp:
                    self._phones.move_to_end(phone_key)
                    return cached_phone[1]
                pixels = self.phone_store.read(phone_key)
                if pixels is not None:
                    icon = self._pixel_icon(pixels)
                    self._remember(self._phones, phone_key, (stamp, icon), 256)
                    return icon
        key = (app or "application").casefold()
        cached = self._apps.get(key)
        if cached is not None and (cached[1] or not executable_path):
            self._apps.move_to_end(key)
            return cached[0]

        if executable_path:
            file_info = QFileInfo(executable_path)
            if file_info.isFile():
                icon = self._file_provider.icon(file_info)
                if not icon.isNull():
                    self._remember(self._apps, key, (icon, True), 256)
                    self._save_application(key, icon)
                    return icon

        if cached is not None:
            self._apps.move_to_end(key)
            return cached[0]
        if installed := self._installed_icon(key):
            self._remember(self._apps, key, (installed, True), 256)
            return installed
        stem = ntpath.splitext(ntpath.basename(key))[0]
        letters = "".join(character for character in stem if character.isalnum()) or "app"
        icon = _monogram(letters, circle=False)
        self._remember(self._apps, key, (icon, False), 256)
        return icon

    def _save_application(self, key: str, icon: QIcon) -> None:
        """Keep the icon, so history still shows it after a restart or an uninstall."""
        if self.app_store is None or self.app_store.fresh(key, time.time()):
            return
        image = (
            icon.pixmap(32, 32)
            .toImage()
            .scaled(
                32,
                32,
                Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            .convertToFormat(QImage.Format.Format_RGBA8888)
        )
        try:
            self.app_store.save(key, base64.b64encode(bytes(image.constBits())).decode("ascii"))
        except (OSError, ValueError):
            # The icon is decoration; recording and review continue without a saved copy.
            return

    def _installed_icon(self, key: str) -> QIcon | None:
        pixels = self.app_store.read(key) if self.app_store else None
        if pixels is not None:
            return self._pixel_icon(pixels)
        path = self.find_executable(key)
        if path and (file_info := QFileInfo(path)).isFile():
            icon = self._file_provider.icon(file_info)
            if not icon.isNull():
                self._save_application(key, icon)
                return icon
        return None

    def website_icon(self, hostname: str) -> QIcon:
        key = hostname.casefold().rstrip(".")
        try:
            stamp = self.site_store.signature(key) if self.site_store else None
        except ValueError:
            # A feed or watch can use a local address; no icon is ever stored for one.
            stamp = None
        cached = self._sites.get(key)
        if cached is not None and self._site_stamps.get(key) == stamp:
            self._sites.move_to_end(key)
            return cached
        pixels = self.site_store.read(key) if self.site_store and stamp is not None else None
        icon = self._pixel_icon(pixels) if pixels is not None else self._website_monogram(key)
        self._remember(self._sites, key, icon, 512)
        self._site_stamps = {host: self._site_stamps.get(host) for host in self._sites}
        self._site_stamps[key] = stamp
        return icon

    @staticmethod
    def _pixel_icon(pixels: bytes) -> QIcon:
        image = QImage(pixels, 32, 32, 128, QImage.Format.Format_RGBA8888).copy()
        return QIcon(QPixmap.fromImage(image))

    @staticmethod
    def _website_monogram(key: str) -> QIcon:
        labels = key.split(".")
        if labels and labels[0] == "www" and len(labels) > 1:
            labels = labels[1:]
        label = labels[0] if labels else "site"
        letters = "".join(character for character in label if character.isalnum()) or "web"
        return _monogram(letters, circle=True)

    def clear(self) -> None:
        self._apps.clear()
        self._sites.clear()
        self._phones.clear()
        self._site_stamps.clear()
