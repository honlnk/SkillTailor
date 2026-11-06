"""P10-08 清理命令：默认干跑，显式 --apply 才删。

    python -m app.retention_entry                # 干跑，打印将删多少
    python -m app.retention_entry --apply        # 真正执行
    python -m app.retention_entry --apply --events-only
    python -m app.retention_entry --apply --revisions-only --keep 10

窗口与保留数默认取 EVENT_RETENTION_DAYS / RETENTION_KEEP_REVISIONS；
被运行、当前指针或共享版本来源引用的修订永不删除（见 modules/retention）。
"""

from __future__ import annotations

import argparse
import json
import sys

from app.infrastructure.logging import configure_logging
from app.modules import retention


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.retention_entry",
                                     description="运行事件与技能修订清理")
    parser.add_argument("--apply", action="store_true",
                        help="真正执行删除；缺省为干跑")
    parser.add_argument("--events-only", action="store_true", help="只清事件")
    parser.add_argument("--revisions-only", action="store_true", help="只清修订")
    parser.add_argument("--retention-days", type=int, default=None,
                        help="事件窗口天数（缺省取配置）")
    parser.add_argument("--keep", type=int, default=None,
                        help="每技能保留的修订数（缺省取配置）")
    args = parser.parse_args(argv)

    if args.events_only and args.revisions_only:
        parser.error("--events-only 与 --revisions-only 不能同时指定")

    configure_logging()
    dry_run = not args.apply

    from app.infrastructure.db import session_scope

    with session_scope() as session:
        result: dict = {}
        if not args.revisions_only:
            result["events"] = retention.prune_run_events(
                session, dry_run=dry_run,
                retention_days=args.retention_days).as_dict()
        if not args.events_only:
            result["revisions"] = retention.prune_skill_revisions(
                session, dry_run=dry_run, keep=args.keep).as_dict()

    json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
