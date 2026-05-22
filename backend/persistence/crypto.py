from __future__ import annotations

import base64
import hashlib
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from backend.config.config import get_settings


def _decode_base64_key(value: str) -> bytes:
    padded = value + "=" * (-len(value) % 4)

    try:
        key = base64.urlsafe_b64decode(padded)
    except Exception as exc:  # noqa: BLE001
        raise ValueError("APP_TOKEN_KEY must be valid base64") from exc

    if len(key) != 32:
        raise ValueError("APP_TOKEN_KEY must decode to 32 bytes")

    return key


def get_token_key() -> bytes:
    settings = get_settings()

    if settings.app_token_key:
        return _decode_base64_key(settings.app_token_key)

    return hashlib.sha256(f"{settings.app_session_secret}:token".encode("utf-8")).digest()


def encrypt_refresh_token(refresh_token: str) -> bytes:
    cipher = AESGCM(get_token_key())
    nonce = os.urandom(12)
    ciphertext = cipher.encrypt(nonce, refresh_token.encode("utf-8"), None)
    return nonce + ciphertext


def decrypt_refresh_token(payload: bytes) -> str:
    if len(payload) < 13:
        raise ValueError("Encrypted token payload is malformed")

    nonce, ciphertext = payload[:12], payload[12:]
    cipher = AESGCM(get_token_key())
    plaintext = cipher.decrypt(nonce, ciphertext, None)
    return plaintext.decode("utf-8")
