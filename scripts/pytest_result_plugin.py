"""由 CI 通过 PYTEST_PLUGINS 显式加载的结构化 pytest 结果记录器。"""

from __future__ import annotations

import json
import os
import pathlib


def pytest_runtest_logreport(report):
    path = pathlib.Path(os.environ["SKILLTAILOR_CI_RESULTS"])
    rows = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    rows.append({"nodeid": report.nodeid, "outcome": report.outcome, "when": report.when,
                 "detail": str(report.longrepr) if report.failed else ""})
    path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
