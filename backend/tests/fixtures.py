"""集成测试数据清理：只处理本用例用户及其拥有的对象。"""

from __future__ import annotations

from sqlalchemy import delete, select, update

from app.modules.repository import models


def settle_password(session, user_ids: list[str]) -> None:
    """把指定用户建模为「已完成首登改密」的普通登录态。

    identity_service.create_user 生成的一律 must_reset_password=True（产品
    要求首登改密）；P26/F1 起待改密会话在 _authenticate_request 统一 403。
    需要以正常登录态调业务接口的 HTTP 用例必须在建号后调用本助手（显式
    列 UPDATE，不依赖身份映射脏标记）。待改密行为本身由
    test_must_reset_gate.py 专测。
    """
    from app.modules.identity import models as identity_models

    session.rollback()
    session.execute(update(identity_models.User).where(
        identity_models.User.id.in_(user_ids)
    ).values(must_reset_password=False))
    session.commit()


def _delete_owned_skills(session, user_ids: list[str]) -> None:
    """删除归这些用户所有/创建的技能、修订与文件（不在入口 rollback）。

    清理序列的入口（cleanup_owned_skills / cleanup_repository）先 rollback
    结束夹具会话可能残留的旧事务快照，再在同一个新事务里完成全部删除：
    REPEATABLE READ 下 setup 里 create_user 末尾的 refresh 会把快照停在
    setup 时刻，用例体在其它连接上提交的行对本会话不可见，漏删会连锁 1451。
    """
    from sqlalchemy import false as sa_false

    from app.modules.skills import models as skills

    ids = [row[0] for row in session.query(skills.Skill.id).filter(
        skills.Skill.owner_user_id.in_(user_ids)).all()]
    revision_ids = {row[0] for row in session.query(skills.SkillRevision.id).filter(
        skills.SkillRevision.created_by.in_(user_ids)).all()}
    if ids:
        revision_ids.update(row[0] for row in session.query(
            skills.SkillRevision.id).filter(
                skills.SkillRevision.skill_id.in_(ids)).all())
    if revision_ids:
        session.execute(delete(skills.SkillFile).where(
            skills.SkillFile.revision_id.in_(revision_ids)))
        session.execute(delete(skills.SkillRevision).where(
            skills.SkillRevision.id.in_(revision_ids)))
    else:
        session.execute(delete(skills.SkillRevision).where(sa_false()))
    if ids:
        session.execute(delete(skills.Skill).where(skills.Skill.id.in_(ids)))


def cleanup_owned_skills(session, user_ids: list[str]) -> None:
    """按所有者清理技能，不再无过滤删除技能/文件/修订整表。

    修订另有 created_by → users 外键：除技能归属外还按创建者兜底删除，
    否则夹具随后删除用户会被 fk_skill_revisions_created_by 卡住。
    """
    session.rollback()
    _delete_owned_skills(session, user_ids)


def cleanup_runs(session, user_ids: list[str]) -> None:
    """删除这些用户名下的全部运行及其子行（事件/步骤/问题/任务/通知）。

    runs.owner_user_id 没有外键：漏删运行不会像技能那样在删用户时报错，
    而是留下孤儿运行和可被认领的队列任务，毒化后续调度/工作线程用例。
    消息行的 run_id 先置空（会话内容不因此消失），waiting_on 先解链。
    """
    from app.modules.conversations.models import ConversationMessage
    from app.modules.jobs_models import Job, TaskNotification
    from app.modules.runtime_models import (
        Run,
        RunEvent,
        RunStep,
        ToolCallResult,
        UserQuestion,
    )

    session.rollback()
    run_ids = [row[0] for row in session.execute(
        select(Run.id).where(Run.owner_user_id.in_(user_ids)))]
    if not run_ids:
        return
    # F3：写工具调用结果记录随运行清理（无外键，显式删避免孤儿行累积）
    session.execute(delete(ToolCallResult).where(
        ToolCallResult.run_id.in_(run_ids)))
    session.execute(Run.__table__.update().where(
        Run.id.in_(run_ids)).values(waiting_on_run_id=None))
    session.execute(ConversationMessage.__table__.update().where(
        ConversationMessage.run_id.in_(run_ids)).values(run_id=None))
    session.execute(delete(UserQuestion).where(
        UserQuestion.run_id.in_(run_ids)))
    session.execute(delete(RunEvent).where(RunEvent.task_id.in_(run_ids)))
    session.execute(delete(RunStep).where(RunStep.run_id.in_(run_ids)))
    session.execute(delete(Job).where(Job.run_id.in_(run_ids)))
    session.execute(delete(TaskNotification).where(
        TaskNotification.run_id.in_(run_ids)))
    session.execute(delete(Run).where(Run.id.in_(run_ids)))


def cleanup_repository(session, owner_id: str, user_ids: list[str] | None = None) -> None:
    """按共享作者清理，解除本范围内的推荐/安装引用。

    没有共享技能时也不能跳过个人技能清理——「保存/试运行不上传」类用例
    只有个人数据，跳过会导致用户删除被修订外键卡住。
    """
    session.rollback()
    users = user_ids or [owner_id]
    ids = [row[0] for row in session.query(models.RepositorySkill.id).filter(
        models.RepositorySkill.created_by == owner_id).all()]
    session.execute(delete(models.Installation).where(
        models.Installation.user_id.in_(users)))
    if not ids:
        _delete_owned_skills(session, users)
        return
    session.execute(models.RepositorySkill.__table__.update().where(
        models.RepositorySkill.id.in_(ids)).values(recommended_version_id=None))
    _delete_owned_skills(session, users)
    session.execute(delete(models.Installation).where(
        models.Installation.repository_skill_id.in_(ids)))
    version_ids = session.query(models.RepositoryVersion.id).filter(
        models.RepositoryVersion.repository_skill_id.in_(ids)).all()
    session.execute(delete(models.RepositoryFile).where(
        models.RepositoryFile.version_id.in_([row[0] for row in version_ids])))
    session.execute(delete(models.RepositoryVersion).where(
        models.RepositoryVersion.repository_skill_id.in_(ids)))
    session.execute(delete(models.RepositorySkill).where(models.RepositorySkill.id.in_(ids)))
