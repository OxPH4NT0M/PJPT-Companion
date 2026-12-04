"""Passphrase-based encryption for account secrets.

The key is derived with scrypt from the passphrase you type when you open an
engagement. Only a random salt and an encrypted check value are stored, so the
passphrase itself never touches disk.
"""
from __future__ import annotations

import base64
import os

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

_CHECK = b"pjpt-companion:key-check:v1"
MIN_PASSPHRASE = 8


class WrongPassphrase(Exception):
    pass


def _derive(passphrase: str, salt: bytes) -> bytes:
    kdf = Scrypt(salt=salt, length=32, n=2**14, r=8, p=1)
    return base64.urlsafe_b64encode(kdf.derive(passphrase.encode("utf-8")))


class Vault:
    def __init__(self, key: bytes):
        self._fernet = Fernet(key)

    @classmethod
    def create(cls, passphrase: str) -> tuple["Vault", bytes, str]:
        if len(passphrase) < MIN_PASSPHRASE:
            raise ValueError(f"Passphrase must be at least {MIN_PASSPHRASE} characters")
        salt = os.urandom(16)
        vault = cls(_derive(passphrase, salt))
        return vault, salt, vault._fernet.encrypt(_CHECK).decode()

    @classmethod
    def unlock(cls, passphrase: str, salt: bytes, check: str) -> "Vault":
        vault = cls(_derive(passphrase, salt))
        try:
            ok = vault._fernet.decrypt(check.encode()) == _CHECK
        except InvalidToken:
            ok = False
        if not ok:
            raise WrongPassphrase("Wrong passphrase")
        return vault

    def encrypt(self, text: str) -> str:
        return self._fernet.encrypt(text.encode("utf-8")).decode()

    def decrypt(self, token: str) -> str:
        return self._fernet.decrypt(token.encode()).decode("utf-8")
