import base64
import binascii
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

VERSION = b"\x01"
NONCE_BYTES = 12
KEY_BYTES = 32


class SecretBox:
    def __init__(self, key: bytes):
        if len(key) != KEY_BYTES:
            raise ValueError("secret box key must be 32 bytes")
        self._aead = AESGCM(key)

    @classmethod
    def from_setting(cls, value: str) -> "SecretBox":
        raw = value.strip()
        for decoder in (
            lambda v: base64.urlsafe_b64decode(v + "=" * (-len(v) % 4)),
            lambda v: base64.b64decode(v + "=" * (-len(v) % 4)),
            binascii.unhexlify,
        ):
            try:
                key = decoder(raw)
            except (binascii.Error, ValueError):
                continue
            if len(key) == KEY_BYTES:
                return cls(key)
        raise ValueError("RADA_TOTP_KEY must decode to 32 bytes (base64 or hex)")

    def encrypt(self, plaintext: bytes, aad: bytes) -> bytes:
        nonce = os.urandom(NONCE_BYTES)
        return VERSION + nonce + self._aead.encrypt(nonce, plaintext, aad)

    def decrypt(self, blob: bytes, aad: bytes) -> bytes:
        if len(blob) < 1 + NONCE_BYTES + 16 or blob[:1] != VERSION:
            raise ValueError("secret_undecryptable")
        nonce, body = blob[1 : 1 + NONCE_BYTES], blob[1 + NONCE_BYTES :]
        try:
            return self._aead.decrypt(nonce, body, aad)
        except InvalidTag as e:
            raise ValueError("secret_undecryptable") from e
