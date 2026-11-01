"""Authenticated encryption helpers for target database credentials."""

from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken
from pydantic import SecretStr


class SecretConfigurationError(ValueError):
    """Raised when the configured target encryption key is missing or invalid."""


class SecretDecryptionError(ValueError):
    """Raised when ciphertext cannot safely be decrypted with the configured key."""


def _fernet(key: SecretStr | str | None) -> Fernet:
    if key is None:
        raise SecretConfigurationError("Target credential encryption is not configured")
    raw_key = key.get_secret_value() if isinstance(key, SecretStr) else key
    try:
        return Fernet(raw_key.encode("ascii"))
    except (ValueError, UnicodeEncodeError):
        raise SecretConfigurationError("Target credential encryption is misconfigured") from None


def encrypt_secret(value: SecretStr | str, key: SecretStr | str | None) -> str:
    """Encrypt a secret for database storage; callers must never log this value."""

    plaintext = value.get_secret_value() if isinstance(value, SecretStr) else value
    if not plaintext:
        raise ValueError("Cannot encrypt an empty credential")
    return _fernet(key).encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_secret(ciphertext: str, key: SecretStr | str | None) -> SecretStr:
    """Decrypt a stored secret, exposing only a masked SecretStr to representations."""

    try:
        plaintext = _fernet(key).decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except SecretConfigurationError:
        raise
    except (InvalidToken, UnicodeEncodeError, UnicodeDecodeError):
        raise SecretDecryptionError("Stored target credential could not be decrypted") from None
    return SecretStr(plaintext)
