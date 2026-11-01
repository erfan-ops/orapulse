"""Argon2id password hashing for OraPulse users."""

from __future__ import annotations

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_PASSWORD_HASHER = PasswordHasher()


def hash_password(password: str) -> str:
    """Return an Argon2id encoded password hash; do not log passwords or hashes."""

    if not 12 <= len(password) <= 1024:
        raise ValueError("Password length must be between 12 and 1024 characters")
    return _PASSWORD_HASHER.hash(password)


def verify_password(password: str, encoded_hash: str) -> bool:
    """Verify a password without exposing parser or mismatch details."""

    try:
        return _PASSWORD_HASHER.verify(encoded_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def password_needs_rehash(encoded_hash: str) -> bool:
    """Check whether a stored password hash should be upgraded on next login."""

    try:
        return _PASSWORD_HASHER.check_needs_rehash(encoded_hash)
    except (VerificationError, InvalidHashError):
        return True
