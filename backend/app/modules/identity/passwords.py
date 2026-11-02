"""口令哈希与生成。

- 哈希：argon2id（argon2-cffi 默认参数），每次哈希自带随机盐，同口令两次哈希不同。
- 验证失败与哈希格式异常一律返回 False，不向上抛口令信息。
- 生成口令：secrets.token_urlsafe（密码学随机），仅用于 bootstrap 与管理员代设
  初始口令，调用方一次性展示/传达，不写日志、不落库明文。
"""

from __future__ import annotations

import secrets

from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError

from app.infrastructure.errors import ValidationAppError

_hasher = PasswordHasher()

PASSWORD_MIN_LENGTH = 12
GENERATED_PASSWORD_BYTES = 18  # token_urlsafe(18) → 24 字符


def hash_password(password: str) -> str:
    validate_password_strength(password)
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (Argon2Error, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    """参数升级探测（首版恒为默认参数，保留给后续加固）。"""
    return _hasher.check_needs_rehash(password_hash)


def validate_password_strength(password: str) -> None:
    if not isinstance(password, str) or len(password) < PASSWORD_MIN_LENGTH:
        raise ValidationAppError(
            f"口令长度至少 {PASSWORD_MIN_LENGTH} 位",
            detail=f"got_length={len(password) if isinstance(password, str) else 'non-str'}",
        )


def generate_password() -> str:
    """生成一次性初始口令（24 字符，含字母数字与 - _）。"""
    return secrets.token_urlsafe(GENERATED_PASSWORD_BYTES)
