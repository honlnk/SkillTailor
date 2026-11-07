"""P04-02 回归：Provider API Key 加密保存（真实 MySQL + 真实 MASTER_KEY）。

只用合成 Key（sk-synthetic-*），不接触真实凭据。主密钥来自部署环境
MASTER_KEY（本地 .env 中的 32 字节 urlsafe base64， tolerate 无 '=' 填充）。
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import uuid

import pytest
from sqlalchemy import delete

from app.infrastructure.db import get_session_factory
from app.modules.models import keycrypto
from app.modules.models import provider_models as models
from app.modules.models import provider_service as svc


class _StubSettings:
    def __init__(self, master_key: str) -> None:
        self.master_key = master_key


def _cleanup(session, provider_id: str) -> None:
    session.flush()
    session.execute(delete(models.PriceRevision).where(models.PriceRevision.provider_id == provider_id))
    session.execute(delete(models.ProviderRevision).where(models.ProviderRevision.provider_id == provider_id))
    session.execute(delete(models.Provider).where(models.Provider.id == provider_id))
    session.commit()


@pytest.fixture()
def env():
    session = get_session_factory()()
    provider = svc.create_provider(session, name=f"t-p042-{uuid.uuid4().hex[:8]}", kind="deepseek")
    yield session, provider
    _cleanup(session, provider.id)
    session.close()


def _alt_master_key() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")


def test_roundtrip_and_storage_shape(env):
    session, provider = env
    secret = f"sk-synthetic-{uuid.uuid4().hex}"
    revision = svc.add_config_revision(
        session, provider_id=provider.id, base_url="https://api.deepseek.com",
        model="deepseek-flash", timeout_ms=30_000, max_retries=0, api_key=secret,
    )
    session.commit()
    assert revision.api_key_ciphertext.startswith("v1:")
    assert secret not in revision.api_key_ciphertext
    assert revision.key_fingerprint == hashlib.sha256(secret.encode()).hexdigest()

    fresh = get_session_factory()()
    try:
        row = fresh.get(models.ProviderRevision, revision.id)
        assert svc.resolve_api_key(fresh, row) == secret
    finally:
        fresh.close()


def test_missing_master_key_fail_closed(env, monkeypatch):
    session, provider = env
    revision = svc.add_config_revision(
        session, provider_id=provider.id, base_url="https://api.deepseek.com",
        model="deepseek-flash", timeout_ms=30_000, max_retries=0,
        api_key=f"sk-synthetic-{uuid.uuid4().hex}",
    )
    monkeypatch.setattr(keycrypto, "get_settings", lambda: _StubSettings(""))
    with pytest.raises(keycrypto.MasterKeyError, match="MASTER_KEY"):
        svc.add_config_revision(
            session, provider_id=provider.id, base_url="https://api.deepseek.com",
            model="deepseek-flash", timeout_ms=30_000, max_retries=0,
            api_key="sk-synthetic-x",
        )
    with pytest.raises(keycrypto.MasterKeyError, match="MASTER_KEY"):
        svc.resolve_api_key(session, revision)


def test_wrong_master_key_rejected(env, monkeypatch):
    session, provider = env
    secret = f"sk-synthetic-{uuid.uuid4().hex}"
    revision = svc.add_config_revision(
        session, provider_id=provider.id, base_url="https://api.deepseek.com",
        model="deepseek-flash", timeout_ms=30_000, max_retries=0, api_key=secret,
    )
    monkeypatch.setattr(keycrypto, "get_settings", lambda: _StubSettings(_alt_master_key()))
    with pytest.raises(keycrypto.DecryptError):
        svc.resolve_api_key(session, revision)


def test_key_save_creates_new_revision_old_unchanged(env):
    session, provider = env
    r1 = svc.add_config_revision(
        session, provider_id=provider.id, base_url="https://api.deepseek.com",
        model="deepseek-flash", timeout_ms=30_000, max_retries=0,
    )
    session.commit()
    secret = f"sk-synthetic-{uuid.uuid4().hex}"
    r2 = svc.add_config_revision(
        session, provider_id=provider.id, base_url="https://api.deepseek.com",
        model="deepseek-flash", timeout_ms=30_000, max_retries=0, api_key=secret,
    )
    assert (r1.revision_no, r2.revision_no) == (1, 2)
    session.expire_all()
    old = session.get(models.ProviderRevision, r1.id)
    assert old.api_key_ciphertext is None and old.key_fingerprint is None
    assert svc.resolve_api_key(session, session.get(models.ProviderRevision, r2.id)) == secret


def test_fingerprint_stable_and_distinguishing(env):
    session, provider = env
    secret = f"sk-synthetic-{uuid.uuid4().hex}"
    other = f"sk-synthetic-{uuid.uuid4().hex}"
    kw = dict(provider_id=provider.id, base_url="https://api.deepseek.com",
              model="deepseek-flash", timeout_ms=30_000, max_retries=0)
    a1 = svc.add_config_revision(session, api_key=secret, **kw)
    a2 = svc.add_config_revision(session, api_key=secret, **kw)
    b = svc.add_config_revision(session, api_key=other, **kw)
    assert a1.key_fingerprint == a2.key_fingerprint
    assert a1.key_fingerprint != b.key_fingerprint
    # 指纹不泄露明文（sha256 单向）
    assert secret not in a1.key_fingerprint


def test_public_view_excludes_secrets(env):
    session, provider = env
    secret = f"sk-synthetic-{uuid.uuid4().hex}"
    revision = svc.add_config_revision(
        session, provider_id=provider.id, base_url="https://api.deepseek.com",
        model="deepseek-flash", timeout_ms=30_000, max_retries=0, api_key=secret,
    )
    view = svc.revision_public_fields(revision)
    dumped = json.dumps(view)
    assert "api_key_ciphertext" not in view
    assert view["has_api_key"] is True and view["key_fingerprint"] == revision.key_fingerprint
    assert secret not in dumped and revision.api_key_ciphertext not in dumped
    # 无 Key 修订的视图
    plain = svc.add_config_revision(
        session, provider_id=provider.id, base_url="https://api.deepseek.com",
        model="deepseek-flash", timeout_ms=30_000, max_retries=1,
    )
    assert svc.revision_public_fields(plain)["has_api_key"] is False


def test_key_never_in_logs(env, caplog):
    session, provider = env
    secret = f"sk-synthetic-{uuid.uuid4().hex}"
    with caplog.at_level(logging.DEBUG, logger="app"):
        revision = svc.add_config_revision(
            session, provider_id=provider.id, base_url="https://api.deepseek.com",
            model="deepseek-flash", timeout_ms=30_000, max_retries=0, api_key=secret,
        )
        svc.resolve_api_key(session, revision)
    for record in caplog.records:
        assert secret not in record.getMessage()
        assert revision.api_key_ciphertext not in record.getMessage()
