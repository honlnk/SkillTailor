"""跨进程授权版本测试的 Worker 子进程（P21/F1 阶段门禁 1）。

流程：解析身份并预热本进程订单白名单缓存 → 通知父进程（ready 文件）→
父进程在另一进程改权（API 同一代码路径）→ 收到 go 后重新解析并再次推导
→ stdout 输出两轮订单 id JSON。父进程据断言旧客户立即不可见、新客户立
即可见——这是「跨进程缓存不能仅按用户标识命中」的唯一可信复现方式。
"""

from __future__ import annotations

import asyncio
import json
import pathlib
import sys
import time


def main() -> int:
    user_id, ready_path, go_path = sys.argv[1], sys.argv[2], sys.argv[3]
    ready, go = pathlib.Path(ready_path), pathlib.Path(go_path)

    from app.modules.tools.authorization import (
        ensure_order_ids, get_actor_scope)

    actor = get_actor_scope(user_id)
    if actor is None:
        print(json.dumps({"error": "actor_unresolvable"}))
        return 2
    before = sorted(asyncio.run(ensure_order_ids(actor)))  # 预热本进程缓存
    ready.write_text("ready", encoding="utf-8")

    deadline = time.time() + 60
    while not go.exists():
        if time.time() > deadline:
            print(json.dumps({"error": "timeout_waiting_go"}))
            return 3
        time.sleep(0.05)

    actor2 = get_actor_scope(user_id)  # 改权后重新解析
    if actor2 is None:
        print(json.dumps({"error": "actor_unresolvable_after"}))
        return 4
    after = sorted(asyncio.run(ensure_order_ids(actor2)))
    print(json.dumps({"before": before, "after": after}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
