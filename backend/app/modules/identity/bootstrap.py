"""默认管理员初始化命令：`python -m app.modules.identity.bootstrap`。

口令来源（二选一，均不写死可公开使用的默认值）：
- .env 的 BOOTSTRAP_ADMIN_PASSWORD（运维显式设置，首登不强制改密）；
- 未设置时生成一次性随机口令，仅打印到本命令输出一次，并标记必须首登改密。

重复执行幂等：管理员已存在即跳过，绝不重置已有口令。
"""

from __future__ import annotations

import sys

from app.infrastructure.config import get_settings
from app.infrastructure.db import session_scope
from app.modules.identity import service


def main() -> int:
    settings = get_settings()
    username = settings.bootstrap_admin_username
    with session_scope() as session:
        result = service.bootstrap_default_admin(
            session, username=username, password=settings.bootstrap_admin_password or None
        )
    if not result.created:
        print(f"[bootstrap] 管理员已存在，跳过：{result.username}（不重置口令）")
        return 0
    if result.generated_password is not None:
        print(f"[bootstrap] 已创建管理员 {result.username}，一次性初始口令（仅显示本次，请立即保存）：")
        print(f"[bootstrap]   {result.generated_password}")
        print("[bootstrap] 该口令已标记必须首次登录后修改。")
    else:
        print(f"[bootstrap] 已创建管理员 {result.username}（口令来自 BOOTSTRAP_ADMIN_PASSWORD）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
