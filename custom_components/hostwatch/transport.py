"""HostWatch v2 authenticated transport."""

import base64
import hmac
import json
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def transport_key(secret: str, endpoint: str, direction: str) -> bytes:
    """Derive separate AES keys per webhook and direction."""
    label = f"hostwatch/v2/{endpoint}/{direction}".encode()
    return hmac.digest(secret.encode(), label, "sha256")


def seal(key: bytes, binding: str, data: dict) -> dict:
    nonce = os.urandom(12)
    raw = json.dumps(data, separators=(",", ":"), allow_nan=False).encode()
    ciphertext = AESGCM(key).encrypt(nonce, raw, binding.encode())
    return {"v": 2, "box": base64.b64encode(nonce + ciphertext).decode("ascii")}


def unseal(key: bytes, binding: str, envelope: dict) -> dict:
    if envelope.get("v") != 2 or not isinstance(envelope.get("box"), str):
        raise ValueError("Invalid encrypted envelope")
    raw = base64.b64decode(envelope["box"], validate=True)
    if len(raw) < 28:
        raise ValueError("Incomplete encrypted envelope")
    data = json.loads(AESGCM(key).decrypt(raw[:12], raw[12:], binding.encode()))
    if not isinstance(data, dict):
        raise ValueError("Invalid encrypted data")
    return data
