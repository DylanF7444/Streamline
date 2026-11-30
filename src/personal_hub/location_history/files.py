"""Domain-separated encrypted location files; plaintext GeoJSON export is explicit."""

import base64
import json
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from personal_hub.location_history.contracts import LocationBatch

FORMAT = "personal-hub-locations-encrypted-v1"
MAX_FILE = 2 * 1024 * 1024
MAX_RAW = 1024 * 1024


def key(passphrase, salt):
    if not isinstance(passphrase, str) or not 12 <= len(passphrase) <= 1024:
        raise ValueError("use a passphrase of 12–1024 characters")
    return Scrypt(salt=salt, length=32, n=16384, r=8, p=1).derive(passphrase.encode("utf-8"))


def encrypt_batch(batch, passphrase, *, salt=None, nonce=None):
    raw = batch.model_dump_json().encode()
    if len(raw) > MAX_RAW:
        raise ValueError("split location export into smaller parts")
    salt, nonce = salt or os.urandom(16), nonce or os.urandom(12)
    if len(salt) != 16 or len(nonce) != 12:
        raise ValueError("invalid encryption parameters")
    ciphertext = AESGCM(key(passphrase, salt)).encrypt(nonce, raw, FORMAT.encode())
    return json.dumps(
        {
            "format": FORMAT,
            **{
                k: base64.b64encode(v).decode()
                for k, v in (("salt", salt), ("nonce", nonce), ("ciphertext", ciphertext))
            },
        },
        separators=(",", ":"),
    ).encode()


def decrypt_batch(data, passphrase):
    if not 1 <= len(data) <= MAX_FILE:
        raise ValueError("location file exceeds its size limit")
    try:
        envelope = json.loads(data)
        if (
            set(envelope) != {"format", "salt", "nonce", "ciphertext"}
            or envelope["format"] != FORMAT
        ):
            raise ValueError("unsupported location file")
        salt, nonce, ciphertext = [
            base64.b64decode(envelope[k], validate=True) for k in ("salt", "nonce", "ciphertext")
        ]
        if len(salt) != 16 or len(nonce) != 12 or len(ciphertext) > MAX_RAW + 16:
            raise ValueError("invalid location file bounds")
        raw = AESGCM(key(passphrase, salt)).decrypt(nonce, ciphertext, FORMAT.encode())
        return LocationBatch.model_validate_json(raw)
    except (InvalidTag, KeyError, TypeError, UnicodeError, ValueError) as error:
        raise ValueError("cannot authenticate or validate the location file") from error
