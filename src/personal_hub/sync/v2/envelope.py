"""Candidate v2 envelopes using the existing sync protection policy and libraries."""

from __future__ import annotations

import json
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from personal_hub.sync.crypto import (
    SyncBundleError,
    SyncPassphraseError,
    _decode,
    _derive_key,
    _encode,
    validate_sync_passphrase,
)
from personal_hub.sync.v2.contracts import MAX_BATCH_BYTES, MAX_BUNDLE_BYTES

ENCRYPTED_FORMAT = "personal-hub-sync-object-bundle-v2"
PLAIN_FORMAT = "personal-hub-sync-object-unencrypted-v2"


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _invalid_constant(_value):
    raise ValueError("non-finite JSON constant")


def parse_json(data: bytes):
    """Reject ambiguous keys/non-finite values; callers bound bytes before parsing."""
    depth, quoted, escaped = 0, False, False
    for character in data:
        if quoted:
            if escaped:
                escaped = False
            elif character == 92:
                escaped = True
            elif character == 34:
                quoted = False
        elif character == 34:
            quoted = True
        elif character in (91, 123):
            depth += 1
            if depth > 32:
                raise ValueError("JSON nesting exceeds the object budget")
        elif character in (93, 125):
            depth -= 1
    return json.loads(data, object_pairs_hook=_unique_pairs, parse_constant=_invalid_constant)


def _json(value) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


class ObjectCodec:
    """None is explicit plaintext; there is no automatic protection downgrade."""

    def __init__(self, passphrase: str | None) -> None:
        validate_sync_passphrase(passphrase)
        self._passphrase = passphrase

    def encode(
        self,
        payload: bytes,
        *,
        plaintext_limit: int = MAX_BATCH_BYTES,
        bundle_limit: int = MAX_BUNDLE_BYTES,
    ) -> bytes:
        if not isinstance(payload, bytes) or not 1 <= len(payload) <= plaintext_limit:
            raise SyncBundleError("Sync object plaintext size is invalid.")
        try:
            content = parse_json(payload)
            if not isinstance(content, dict):
                raise ValueError("object required")
            if self._passphrase is None:
                result = _json({"format": PLAIN_FORMAT, "payload": content})
            else:
                salt, nonce = os.urandom(16), os.urandom(12)
                ciphertext = AESGCM(_derive_key(self._passphrase, salt)).encrypt(
                    nonce, payload, ENCRYPTED_FORMAT.encode("ascii")
                )
                result = _json(
                    {
                        "format": ENCRYPTED_FORMAT,
                        "kdf": "scrypt",
                        "cipher": "aes-256-gcm",
                        "salt": _encode(salt),
                        "nonce": _encode(nonce),
                        "ciphertext": _encode(ciphertext),
                    }
                )
        except (TypeError, ValueError, UnicodeError, RecursionError) as error:
            raise SyncBundleError("Sync object content is invalid.") from error
        if len(result) > bundle_limit:
            raise SyncBundleError("Sync object envelope exceeds its byte limit.")
        return result

    def decode(
        self,
        bundle: bytes,
        *,
        plaintext_limit: int = MAX_BATCH_BYTES,
        bundle_limit: int = MAX_BUNDLE_BYTES,
    ) -> bytes:
        if not isinstance(bundle, bytes) or not 1 <= len(bundle) <= bundle_limit:
            raise SyncBundleError("Sync object envelope size is invalid.")
        try:
            envelope = parse_json(bundle)
            if not isinstance(envelope, dict):
                raise ValueError("object required")
            if self._passphrase is None:
                if set(envelope) != {"format", "payload"} or envelope["format"] != PLAIN_FORMAT:
                    raise ValueError("protection mismatch")
                if not isinstance(envelope["payload"], dict):
                    raise ValueError("object required")
                payload = _json(envelope["payload"])
            else:
                if set(envelope) != {"format", "kdf", "cipher", "salt", "nonce", "ciphertext"} or (
                    envelope["format"] != ENCRYPTED_FORMAT
                    or envelope["kdf"] != "scrypt"
                    or envelope["cipher"] != "aes-256-gcm"
                ):
                    raise ValueError("protection mismatch")
                salt = _decode(envelope["salt"], name="salt", length=16)
                nonce = _decode(envelope["nonce"], name="nonce", length=12)
                ciphertext = _decode(envelope["ciphertext"], name="ciphertext")
                payload = AESGCM(_derive_key(self._passphrase, salt)).decrypt(
                    nonce, ciphertext, ENCRYPTED_FORMAT.encode("ascii")
                )
        except InvalidTag as error:
            raise SyncPassphraseError("Sync object protection could not be verified.") from error
        except (TypeError, ValueError, UnicodeError, RecursionError) as error:
            raise SyncBundleError("Sync object envelope or protection is invalid.") from error
        if len(payload) > plaintext_limit:
            raise SyncBundleError("Sync object plaintext exceeds its byte limit.")
        try:
            if not isinstance(parse_json(payload), dict):
                raise ValueError("object required")
        except (TypeError, ValueError, UnicodeError, RecursionError) as error:
            raise SyncBundleError("Sync object plaintext is invalid.") from error
        return payload
