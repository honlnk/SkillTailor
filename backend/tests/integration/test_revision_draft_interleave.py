"""P9/F2 回归：保存修订的草稿并发安全（失败先行，真实 MySQL 双事务 + 屏障）。

缺陷：save_revision_from_draft 先无锁读草稿（A），期间另一事务保存新草稿
（B）并提交，随后修订仍以内存里的旧 A 创建并清空草稿——B 被无声删除。
修复口径（产品决策 4）：进入服务即锁定技能行，读草稿、全图校验、建修订、
移动当前指针、清空草稿在同一把锁与同一事务内完成；保存草稿与保存修订
共用同一把行锁。

交错强制：屏障挂在 storage._get_skill 的首次 for_update 调用上——旧实现
该调用发生在「读草稿之后」（B 可趁虚提交）；新实现该调用就是入口锁
（B 必须等待）。两条路径都经过同一屏障点，测试对两种实现都公平。
"""

from __future__ import annotations

import threading
import uuid

import pytest
from sqlalchemy import delete, select

from app.infrastructure.db import get_session_factory
from app.modules.identity import models as identity_models
from app.modules.identity import service as identity_service
from app.modules.skills import crud, models, storage
from tests.fixtures import cleanup_owned_skills, settle_password

PASSWORD = "t-P9-pw-abcdef-123456"


def _files(marker: str) -> dict[str, str]:
    return {
        "SKILL.md": f"# 草稿并发技能（{marker}）\n查询演示数据。",
        "workflow.json": (
            '{"schema_version":"1.0","id":"draft-il","inputs_schema":'
            '{"type":"object","properties":{},"required":[]},'
            '"dependencies":[{"tool":"query_database","contract_version":"1"}],'
            '"entry":"done","nodes":[{"id":"done","type":"output",'
            '"value":{"ok":true}}]}'),
    }


@pytest.fixture()
def env():
    session = get_session_factory()()
    prefix = f"t-p9d-{uuid.uuid4().hex[:8]}"
    owner, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-owner",
        password=PASSWORD, display_name="P9 草稿并发 所有者")
    settle_password(session, [owner.id])
    skill, _ = storage.create_skill(
        session, owner_user_id=owner.id, name=f"草稿并发-{uuid.uuid4().hex[:6]}",
        files=_files("base"))
    session.commit()
    yield {"session": session, "owner": owner, "skill": skill}

    session.rollback()
    cleanup_owned_skills(session, [owner.id])
    session.execute(
        delete(identity_models.AuthSession).where(
            identity_models.AuthSession.user_id == owner.id))
    session.execute(
        delete(identity_models.UserCustomerScope).where(
            identity_models.UserCustomerScope.user_id == owner.id))
    session.execute(
        delete(identity_models.User).where(identity_models.User.id == owner.id))
    session.commit()
    session.close()


def _latest_revision_files(session, skill_id: str) -> dict[str, str]:
    revision = session.execute(
        select(models.SkillRevision)
        .where(models.SkillRevision.skill_id == skill_id)
        .order_by(models.SkillRevision.revision_no.desc()).limit(1)
    ).scalar_one()
    rows = session.execute(
        select(models.SkillFile).where(models.SkillFile.revision_id == revision.id)
    ).scalars().all()
    return {f.path: f.content for f in rows}


def test_concurrent_draft_save_survives_revision_interleave(env, monkeypatch):
    """「读取 A → 保存 B → 完成 A」交错：B 的内容必在某处（修订或草稿），
    绝不被修订流程无声删除。"""
    session, owner, skill = env["session"], env["owner"], env["skill"]
    files_a, files_b = _files("A"), _files("B")

    crud.save_draft(session, actor_user_id=owner.id, skill_id=skill.id,
                    files=files_a)
    session.commit()

    # 屏障：首次 for_update 读技能行时先放行 B、再继续 A。
    # 旧实现此时才刚要拿锁（B 已可提交）；新实现这里已持锁（B 必须等）。
    entered = threading.Event()
    release = threading.Event()
    real_get = storage._get_skill
    calls = {"n": 0}

    def barrier_get_skill(sess, skill_id, *, for_update=False):
        if for_update:
            calls["n"] += 1
            if calls["n"] == 1:
                entered.set()
                assert release.wait(timeout=15), "屏障释放超时"
        return real_get(sess, skill_id, for_update=for_update)

    monkeypatch.setattr(storage, "_get_skill", barrier_get_skill)

    outcome: dict[str, object] = {}

    def save_revision_tx():
        s = get_session_factory()()
        try:
            crud.save_revision_from_draft(
                s, actor_user_id=owner.id, skill_id=skill.id,
                display_version="A 修订")
            s.commit()
            outcome["revision"] = "ok"
        except BaseException as exc:  # 线程内异常带回主线程断言
            s.rollback()
            outcome["revision"] = repr(exc)
        finally:
            s.close()

    def save_draft_tx():
        s = get_session_factory()()
        try:
            crud.save_draft(s, actor_user_id=owner.id, skill_id=skill.id,
                            files=files_b)
            s.commit()
            outcome["draft"] = "ok"
        except BaseException as exc:
            s.rollback()
            outcome["draft"] = repr(exc)
        finally:
            s.close()

    t1 = threading.Thread(target=save_revision_tx)
    t1.start()
    assert entered.wait(timeout=15), "修订保存未到达屏障"
    t2 = threading.Thread(target=save_draft_tx)
    t2.start()
    t2.join(timeout=2.0)  # 观察窗：B 是否能在 A 持锁期间完成
    release.set()         # 无论 B 是否已潜入，放行 A 完成
    t1.join(timeout=30)
    t2.join(timeout=30)
    assert not t1.is_alive() and not t2.is_alive(), "交错未收敛（锁等待超时）"
    assert outcome == {"revision": "ok", "draft": "ok"}, outcome

    session.rollback()
    session.expire_all()
    # 不变量：B 的内容必在某处——要么成为修订（B 先提交，A 读到 B），
    # 要么留作草稿（A 先持锁，B 随后写入）。旧实现两条都做不到：
    # 修订取走旧 A 后清空草稿，B 被无声删除。
    revision_md = _latest_revision_files(session, skill.id)["SKILL.md"]
    draft = crud.get_draft(session, actor_user_id=owner.id, skill_id=skill.id)
    draft_md = draft["SKILL.md"] if draft else None
    if revision_md == files_a["SKILL.md"]:
        assert draft_md == files_b["SKILL.md"], "修订取走 A 后 B 被无声删除"
    else:
        assert revision_md == files_b["SKILL.md"], \
            f"修订既不是 A 也不是 B：{revision_md!r}"
        assert draft_md is None, "修订已取走 B，草稿应已清空"


def test_plain_revision_save_clears_draft(env):
    """无冲突路径回归：正常保存修订后草稿清空、指针移动。"""
    session, owner, skill = env["session"], env["owner"], env["skill"]
    crud.save_draft(session, actor_user_id=owner.id, skill_id=skill.id,
                    files=_files("solo"))
    revision = crud.save_revision_from_draft(
        session, actor_user_id=owner.id, skill_id=skill.id,
        display_version="正常 1")
    session.commit()
    session.expire_all()
    fresh = session.get(models.Skill, skill.id)
    assert fresh.current_revision_id == revision.id
    assert fresh.draft_files is None and fresh.draft_updated_at is None
    assert _latest_revision_files(session, skill.id)["SKILL.md"] \
        == _files("solo")["SKILL.md"]


def test_revision_save_without_draft_rejected_unchanged(env):
    """校验失败回滚且草稿不变：坏草稿不产生修订、不清空。"""
    session, owner, skill = env["session"], env["owner"], env["skill"]
    crud.save_draft(session, actor_user_id=owner.id, skill_id=skill.id,
                    files=_files("keep"))
    session.commit()
    before = session.get(models.Skill, skill.id).current_revision_id

    bad = _files("bad")
    bad["workflow.json"] = "{ 不是合法 JSON"
    # 直接改草稿为坏内容（草稿层不校验图），保存修订必须过全图校验并拒绝
    crud.save_draft(session, actor_user_id=owner.id, skill_id=skill.id,
                    files=bad)
    session.commit()
    with pytest.raises(storage.SkillFileRejected):
        crud.save_revision_from_draft(
            session, actor_user_id=owner.id, skill_id=skill.id)
    session.rollback()

    session.expire_all()
    fresh = session.get(models.Skill, skill.id)
    assert fresh.current_revision_id == before  # 指针未动
    assert fresh.draft_files is not None  # 草稿保持原样（仍是坏草稿，未被清空）
    from sqlalchemy import func
    count = session.execute(
        select(func.count()).select_from(models.SkillRevision).where(
            models.SkillRevision.skill_id == skill.id)).scalar_one()
    assert count == 1  # 只剩初始修订，没有新增
