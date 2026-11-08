"""按最新筛查规则复扫共享仓库全部既有版本（P18/F1），不输出任何密文。

背景：上传时凭据阻断只对「今后」的上传生效；规则收紧（如标准 JSON 键值
识别）之前入库的共享包必须复扫。口径：

- 复扫命中凭据类发现 → 合并进版本 scan_flags（掩码摘录）：
  - 待验证（pending）版本不得发布（storage.set_version_status 门禁）；
  - 已发布（published）版本停止新安装/升级（service.install/upgrade 门禁），
    并在 apply 模式撤销指向它的推荐指针；
  - 已安装副本一律保留（不静默删除），由技能清单 repository_credential_risk
    与版本详情 credential_blocked 提示风险；
- 处理记录（status_note）追加 rescan_block 条目留审计；
- 输出只含技能名/版本号/路径/类型/掩码摘录与计数，绝不回显完整密文。

连接：--database-url 显式指定，或沿用应用部署环境（MYSQL_*，缺省 skilltailor）。
拒绝：SKILLTAILOR_TEST_MODE=1；目标库为 skilltailor_test（除非
--allow-test-database，仅供本脚本自身测试使用）。

用法：
  python scripts/rescan_repository_packages.py --database-url mysql+pymysql://user:pwd@host:3306/skilltailor           # 预演
  python scripts/rescan_repository_packages.py --database-url ... --apply                                          # 落库
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from sqlalchemy import create_engine, func, select  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402


def _database_url(explicit: str | None) -> str:
    if explicit:
        return explicit
    user = os.getenv("MYSQL_USER", "skilltailor_app")
    password = os.getenv("MYSQL_PASSWORD", "")
    host = os.getenv("MYSQL_HOST", "127.0.0.1")
    port = os.getenv("MYSQL_PORT", "3306")
    database = os.getenv("MYSQL_DATABASE", "skilltailor")
    if not password:
        raise SystemExit("缺少 MYSQL_PASSWORD（应用部署环境）或 --database-url")
    return (f"mysql+pymysql://{user}:{password}@{host}:{port}/{database}"
            "?charset=utf8mb4")


def _merged_findings(existing: list[dict], new_findings: list) -> list[dict]:
    """合并去重（按 path+kind+excerpt）；已记录的发现不重复追加。"""
    merged = list(existing)
    seen = {(f.get("path"), f.get("kind"), f.get("excerpt")) for f in merged}
    for f in new_findings:
        key = (f.path, f.kind, f.excerpt)
        if key not in seen:
            seen.add(key)
            merged.append({"path": f.path, "kind": f.kind, "excerpt": f.excerpt})
    return merged


def main() -> int:
    parser = argparse.ArgumentParser(
        description="按最新筛查规则复扫共享仓库既有版本（P18/F1，不输出密文）")
    parser.add_argument("--database-url", default=None,
                        help="目标应用库连接串（缺省用 MYSQL_* 部署环境）")
    parser.add_argument("--apply", action="store_true",
                        help="落库（缺省预演：只报告不写入）")
    parser.add_argument("--allow-test-database", action="store_true",
                        help="允许指向 skilltailor_test（仅供本脚本自身测试）")
    args = parser.parse_args()

    if os.getenv("SKILLTAILOR_TEST_MODE"):
        print("SKILLTAILOR_TEST_MODE=1：测试模式禁止复扫应用库", file=sys.stderr)
        return 2
    url = _database_url(args.database_url)
    if "skilltailor_test" in url and not args.allow_test_database:
        print("复扫目标不得指向独立测试库（如确需测试本脚本请 --allow-test-database）",
              file=sys.stderr)
        return 2
    mode = "APPLY（落库）" if args.apply else "DRY-RUN（预演，不写入）"
    # 只回显目标与账号名，绝不输出连接串（含口令）
    masked_target = url.split("@")[-1]
    print(f"复扫目标：{masked_target}  模式：{mode}")

    from app.modules.repository import models, screening, storage

    engine = create_engine(url)
    Session = sessionmaker(engine)
    session = Session()
    scanned = hits_new = hits_known = published_hits = 0
    revoked_recommendations = installs_affected = 0
    try:
        versions = list(session.execute(
            select(models.RepositoryVersion)
            .order_by(models.RepositoryVersion.created_at)
        ).scalars())
        for version in versions:
            scanned += 1
            files = storage.version_files(session, version.id)
            existing = json.loads(version.scan_flags) if version.scan_flags else []
            findings = screening.scan_credentials(files)
            findings += screening.scan_business_data(files)
            merged = _merged_findings(existing, findings)
            blocked = screening.credential_findings(merged)
            if not blocked:
                continue
            skill = storage.get_skill(session, version.repository_skill_id)
            new_blocked = screening.credential_findings(merged) != \
                screening.credential_findings(existing)
            hits_new += 1 if new_blocked else 0
            hits_known += 0 if new_blocked else 1
            installs = session.execute(
                select(models.Installation)
                .where(models.Installation.repository_version_id
                       == version.id)).scalars().all()
            installs_affected += len(installs)
            paths = "、".join(sorted({f.get("path", "?") for f in blocked})[:3])
            print(f"命中：{skill.name} v{version.version_no}"
                  f"（{version.status}）凭据类 {len(blocked)} 处（如 {paths}）"
                  f"｜已安装副本 {len(installs)} 份（保留并提示风险）")
            for f in blocked[:5]:  # 摘录在扫描时已掩码
                print(f"  - {f.get('path')}：{f.get('kind')}（{f.get('excerpt')}）")
            if not args.apply:
                continue

            version.scan_flags = json.dumps(merged, ensure_ascii=False)
            if not new_blocked:
                continue  # 既有命中已处理过：scan_flags 幂等合并即止，审计不重复

            published_hits += 1 if version.status == "published" else 0
            if version.status == "published":
                note = (f"复扫命中疑似凭据 {len(blocked)} 处"
                        f"（{paths}），停止新安装/升级")
                if skill.recommended_version_id == version.id:
                    skill.recommended_version_id = None
                    note += "；撤销推荐指针"
                    revoked_recommendations += 1
            else:
                note = (f"复扫命中疑似凭据 {len(blocked)} 处"
                        f"（{paths}），阻断发布")
            now = session.execute(select(func.now())).scalar()
            stamp = now.strftime("%Y-%m-%d %H:%M")
            entry = f"[{stamp}][rescan_block] {note}"
            version.status_note = ((version.status_note + "\n")
                                   if version.status_note else "") + entry
        if args.apply:
            session.commit()
        else:
            session.rollback()
    finally:
        session.close()
        engine.dispose()

    print(f"完成：扫描版本 {scanned} 个；凭据命中版本 {hits_new + hits_known} 个"
          f"（新命中 {hits_new}、既有 {hits_known}）；涉及已安装副本"
          f" {installs_affected} 份（保留）")
    if args.apply:
        print(f"落库：发布中版本处理 {published_hits} 个；撤销推荐指针"
              f" {revoked_recommendations} 个；审计见各版本 status_note")
    else:
        print("预演未写入任何数据；确认后加 --apply 执行")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
