"""The two ways a maker's web page seals a first password.

A camera with no password yet cannot check a login, so its page encrypts the
new one with a key the two sides agree on for that moment. Imported only when a
camera asks for it.
"""
from __future__ import annotations

import base64
import binascii
import secrets

from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes


def _zero_pad(data: bytes) -> bytes:
    return data + b"\0" * (-len(data) % 16)


def aes(data: bytes, key: bytes, iv: bytes | None = None) -> bytes:
    """AES, zero padded: CBC with an ``iv``, else the ECB some firmware wants."""
    mode = modes.CBC(iv) if iv is not None else modes.ECB()
    enc = Cipher(algorithms.AES(key), mode).encryptor()
    return enc.update(_zero_pad(data)) + enc.finalize()


def seal_for_key(plain: bytes, public: str) -> dict:
    """Dahua's envelope. ``public`` is "N:<hex>,E:<hex>".

    A one-time key goes out under the camera's RSA key and the text under the
    one-time key: ``{"cipher", "salt", "content"}``.
    """
    parts = dict(p.split(":", 1) for p in public.split(","))
    key = rsa.RSAPublicNumbers(int(parts["E"], 16), int(parts["N"], 16)).public_key()
    once = "".join(secrets.choice("0123456789") for _ in range(32)).encode()
    return {"cipher": "RPAC-256",
            "salt": key.encrypt(once, padding.PKCS1v15()).hex(),
            "content": base64.b64encode(aes(plain, once, b"0" * 16)).decode()}


class Challenge:
    """Hikvision's exchange: the camera sends a random text under our key."""

    def __init__(self) -> None:
        self._key = rsa.generate_private_key(public_exponent=65537, key_size=1024)

    def public(self) -> str:
        """The modulus in hex, as base64."""
        modulus = f"{self._key.public_key().public_numbers().n:x}".encode()
        return base64.b64encode(modulus).decode()

    def seal(self, answer: str, password: str) -> str:
        """The password as the camera wants it, given its base64 ``answer``."""
        sealed = binascii.unhexlify(base64.b64decode(answer))
        # 32 hex characters, at the end of whatever the camera put before them.
        text = self._key.decrypt(sealed, padding.PKCS1v15())[-32:]
        # ECB, although one edition of the maker's guide says CBC: every working
        # client and the later guide use ECB.
        out = aes(text[:16] + password.encode(), binascii.unhexlify(text))
        return base64.b64encode(out.hex().encode()).decode()
