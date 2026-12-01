"""Tiny password helper (PBKDF2-HMAC-SHA256, standard library only)."""
import hashlib, hmac, os

ITERATIONS = 120_000


def hash_password(password: str, salt: bytes | None = None) -> tuple[bytes, bytes]:
    salt = salt or os.urandom(16)
    return salt, hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)


def verify_password(password: str, salt: bytes, expected: bytes) -> bool:
    _, h = hash_password(password, salt)
    return hmac.compare_digest(h, expected)
