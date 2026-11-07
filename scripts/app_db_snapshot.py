"""对默认应用库做只读结构+校验和快照，用于集成测试前后不变性证明。

连接串只认 APP_DB_SNAPSHOT_URL 环境变量；禁止指向 skilltailor_test。
输出只包含表名和 CHECKSUM 值，不包含任何业务数据或凭据。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from sqlalchemy import create_engine, text


def snapshot(url: str) -> dict[str, str | None]:
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            tables = [row[0] for row in conn.execute(text(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = DATABASE() AND table_type = 'BASE TABLE' "
                "ORDER BY table_name"
            ))]
            result: dict[str, str | None] = {}
            for table in tables:
                checksum = conn.execute(text(f"CHECKSUM TABLE `{table}`")).one()
                result[table] = None if checksum[1] is None else str(checksum[1])
            return result
    finally:
        engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="快照 JSON 输出路径")
    args = parser.parse_args()
    url = os.getenv("APP_DB_SNAPSHOT_URL", "").strip()
    if not url:
        print("必须显式提供 APP_DB_SNAPSHOT_URL（只读应用库连接）", file=sys.stderr)
        return 2
    if "skilltailor_test" in url:
        print("快照目标不得指向独立测试库", file=sys.stderr)
        return 2
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(snapshot(url), ensure_ascii=False, sort_keys=True),
                           encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
