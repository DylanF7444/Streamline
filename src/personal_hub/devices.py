"""Local device names and shared-folder import choices; never synchronized."""

import hashlib
import re

NAME_PREFIX = "devices.name."
REMOVED_PREFIX = "devices.removed."
PEER_ID = re.compile(r"^[a-f0-9]{32}$")


def name_key(identity):
    return NAME_PREFIX + hashlib.sha256(identity.encode()).hexdigest()


def device_name(settings, identity, fallback):
    value = settings.get(name_key(identity))
    return value if isinstance(value, str) and value.strip() else fallback


def rename_device(settings, identity, name):
    name = name.strip()
    if not name or len(name) > 120 or any(ord(char) < 32 for char in name):
        raise ValueError("Use a device name of 1–120 characters without control characters.")
    settings.set(name_key(identity), name)


def removed_peers(settings):
    return frozenset(
        key.removeprefix(REMOVED_PREFIX)
        for key, value in settings.all().items()
        if key.startswith(REMOVED_PREFIX)
        and value is True
        and PEER_ID.fullmatch(key.removeprefix(REMOVED_PREFIX))
    )


def managed_peers(settings):
    return frozenset(
        key.removeprefix(REMOVED_PREFIX)
        for key, value in settings.all().items()
        if key.startswith(REMOVED_PREFIX)
        and isinstance(value, bool)
        and PEER_ID.fullmatch(key.removeprefix(REMOVED_PREFIX))
    )
