"""统一对象归属检查（P03-04）。

会话、任务、运行、问题、技能与下载等用户维度对象，在服务层入口统一经
ensure_owned 校验“操作者 = 所有者”，不满足即抛调用方指定的异常
（服务层沿用各自异常类型以保持契约；HTTP 层用 errors.PermissionDeniedError）。
"""

from __future__ import annotations

from typing import Callable


def ensure_owned(
    *,
    owner_user_id: str | None,
    actor_user_id: str,
    what: str,
    exc_factory: Callable[[str], Exception],
) -> None:
    """owner_user_id 与 actor_user_id 不一致即抛 exc_factory(消息)。

    owner_user_id 为 None（对象无归属）同样拒绝：无主对象不得被任何用户操作。
    """
    if owner_user_id != actor_user_id:
        raise exc_factory(f"只能操作本人的{what}")
