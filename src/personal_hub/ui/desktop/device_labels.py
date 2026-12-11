"""Compact labels for Personal Hub device identities."""

from __future__ import annotations

import re

_DEVICE_ID = re.compile(r"^[a-f0-9]{32}$")


def device_origin_label(device_id: str | None, local_device_id: str | None = None) -> str:
    """Describe an origin without exposing a full device identifier."""

    if not isinstance(device_id, str) or _DEVICE_ID.fullmatch(device_id) is None:
        return "Origin device not recorded"
    if device_id == local_device_id:
        return "This PC"
    return f"Other PC · ID {device_id[:12]}"
