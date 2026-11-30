"""Small cross-platform AES-GCM protocol. The relay never receives the content key."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
from urllib.parse import urlsplit

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_PLAINTEXT = 600_000
MAX_ENVELOPE = 810_000
MAX_RESPONSE = 8_200_000
TOKEN = re.compile(r"[A-Za-z0-9_-]{43,128}\Z")
IDENTITY = re.compile(r"[a-f0-9]{64}\Z")
MAILBOX = re.compile(r"[a-f0-9]{32}\Z")


def relay_origin(value: str) -> str:
    """Only explicit public DNS origins on standard HTTPS; no paths or credentials."""
    try:
        url = urlsplit(value)
        host = url.hostname or ""
        if (
            len(value) > 253
            or url.scheme != "https"
            or url.port not in (None, 443)
            or url.username is not None
            or url.password is not None
            or url.query
            or url.fragment
            or url.path not in ("", "/")
            or not re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9.-]*[a-zA-Z0-9])?", host)
            or "." not in host
            or host.lower().endswith((".local", ".localhost", ".internal"))
            or all(part.isdigit() for part in host.split("."))
        ):
            raise ValueError
        return "https://" + host.lower()
    except (ValueError, TypeError):
        raise ValueError("Enter a public HTTPS relay hostname without a path or port.") from None


def unb64(value: str, length: int | None = None) -> bytes:
    data = base64.b64decode(value, validate=True)
    if length is not None and len(data) != length:
        raise ValueError("invalid encoded length")
    return data


def b64(value: bytes) -> str:
    return base64.b64encode(value).decode("ascii")


class Envelope(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    v: int = Field(ge=1, le=1)
    id: str = Field(pattern=r"^[a-f0-9]{64}$")
    nonce: str = Field(min_length=16, max_length=16)
    body: str = Field(min_length=24, max_length=800_024)

    @field_validator("nonce")
    @classmethod
    def valid_nonce(cls, value):
        unb64(value, 12)
        return value

    @field_validator("body")
    @classmethod
    def valid_body(cls, value):
        if not 16 <= len(unb64(value)) <= MAX_PLAINTEXT + 16:
            raise ValueError("invalid ciphertext size")
        return value


def message_id(key: bytes, plaintext: bytes) -> str:
    return hmac.new(key, b"batch\n" + plaintext, hashlib.sha256).hexdigest()


def seal(key: bytes, mailbox: str, identifier: str, kind: str, plaintext: bytes, *, nonce=None):
    if len(key) != 32 or len(plaintext) > MAX_PLAINTEXT:
        raise ValueError("invalid encryption bounds")
    if not MAILBOX.fullmatch(mailbox) or not IDENTITY.fullmatch(identifier):
        raise ValueError("invalid envelope identity")
    if kind not in {"batch", "receipt"}:
        raise ValueError("invalid envelope purpose")
    nonce = secrets.token_bytes(12) if nonce is None else nonce
    aad = f"personal-hub-cloud-v1\n{mailbox}\n{identifier}\n{kind}".encode()
    return Envelope(
        v=1, id=identifier, nonce=b64(nonce), body=b64(AESGCM(key).encrypt(nonce, plaintext, aad))
    ).model_dump()


def open_envelope(key: bytes, mailbox: str, value, kind: str) -> bytes:
    envelope = Envelope.model_validate(value)
    aad = f"personal-hub-cloud-v1\n{mailbox}\n{envelope.id}\n{kind}".encode()
    plaintext = AESGCM(key).decrypt(unb64(envelope.nonce, 12), unb64(envelope.body), aad)
    if kind == "batch" and not hmac.compare_digest(message_id(key, plaintext), envelope.id):
        raise ValueError("batch identity mismatch")
    return plaintext


def encode_payload(kind, batch) -> bytes:
    return json.dumps(
        {"kind": kind, "batch": batch}, separators=(",", ":"), ensure_ascii=False
    ).encode()
