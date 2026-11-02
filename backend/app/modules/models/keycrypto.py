"""Provider API Key 加密原语（P04-02）。

- 主密钥来自部署环境 MASTER_KEY（32 字节，urlsafe base64，容忍缺省 '=' 填充），
  与会话密钥同一部署约定；缺失或格式错误时加密/解密一律 fail-closed。
- 密文带 "v1:" 版本前缀（Fernet：AES-128-CBC + HMAC-SHA256，含时间戳与 IV），
  为将来算法轮换保留空间。
- 指纹 = sha256(明文) 十六进制，供管理页显示“已配置 Key”而不泄露内容；
  指纹对同一 Key 稳定、对不同 Key 可区分。
- 明文只在本模块与调用入口（P04-04）之间流动：不写日志、不回传 API、
  不进入 checkpoint、事件或模型上下文。
"""

from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app.infrastructure.config import get_settings

CIPHERTEXT_PREFIX = "v1:"
MASTER_KEY_BYTES = 32


class MasterKeyError(RuntimeError):
    """主密钥缺失或不可用——fail-closed，调用方不得降级为明文存储。"""


class DecryptError(RuntimeError):
    """密文损坏或主密钥不匹配。"""


def _fernet() -> Fernet:
    master_key = (get_settings().master_key or "").strip()
    if not master_key:
        raise MasterKeyError("MASTER_KEY 未设置：不能保存或读取 Provider 凭据")
    try:
        raw = base64.urlsafe_b64decode(master_key + "=" * (-len(master_key) % 4))
        if len(raw) != MASTER_KEY_BYTES:
            raise ValueError(f"expected {MASTER_KEY_BYTES} bytes, got {len(raw)}")
        return Fernet(base64.urlsafe_b64encode(raw))
    except (ValueError, TypeError) as exc:
        raise MasterKeyError(f"MASTER_KEY 格式无效（需 {MASTER_KEY_BYTES} 字节 urlsafe base64）") from exc


def encrypt_api_key(plaintext: str) -> str:
    if not plaintext or not plaintext.strip():
        raise ValueError("api_key must be a nonempty string")
    return CIPHERTEXT_PREFIX + _fernet().encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_api_key(ciphertext: str) -> str:
    if not isinstance(ciphertext, str) or not ciphertext.startswith(CIPHERTEXT_PREFIX):
        raise DecryptError("unrecognized api key ciphertext format")
    try:
        return _fernet().decrypt(ciphertext[len(CIPHERTEXT_PREFIX):].encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise DecryptError("api key ciphertext invalid or master key mismatch") from exc


def key_fingerprint(plaintext: str) -> str:
    if not plaintext:
        raise ValueError("api_key must be a nonempty string")
    return hashlib.sha256(plaintext.encode("utf-8")).hexdigest()
