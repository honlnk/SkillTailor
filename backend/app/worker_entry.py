"""Worker 进程入口：无公开 HTTP 入口，通过 MySQL 任务表领取任务。

领取 → 执行 → 完成（app.modules.worker.run_worker_once）；空闲时按轮询间隔
休眠。租约时长取配置与 agent 预算的较大者——对话任务的模型轮次可能远超
最小工作流时长，租约先于任务过期会造成执行中被接管的重跑。

崩溃语义（P02-02/03）：进程被杀后任务随租约失效被其他 Worker 接管，
图执行与问题/事件写入均幂等，重复执行不产生重复效果。
"""

from __future__ import annotations

import os
import signal
import socket
import sys
import time
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.infrastructure.config import get_settings
from app.infrastructure.logging import configure_logging, get_logger

logger = get_logger(__name__)


class Worker:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.running = True
        self.worker_id = f"{socket.gethostname()}-{os.getpid()}"
        self._saver = None

    def stop(self, *_args) -> None:
        logger.info("worker_stop_requested")
        self.running = False

    def _ensure_saver(self):
        if self._saver is None:
            from app.infrastructure.checkpointer import build_checkpointer_from_settings

            self._saver = build_checkpointer_from_settings()
        return self._saver

    def run_once(self) -> int:
        """单次轮询：领取并执行一个任务；空闲休眠。返回处理条数（0 或 1）。"""
        from app.modules.agent import AgentLimits
        from app.modules.worker import run_worker_once

        lease = max(self.settings.worker_lease_seconds,
                    int(AgentLimits().total_budget_seconds) + 60)
        outcome = run_worker_once(self._ensure_saver(), self.worker_id,
                                  lease_seconds=lease)
        status = outcome.get("status")
        if status == "idle":
            # 空闲对账：补写终态运行丢失的 run_finished（强杀窗口，见 worker 模块）
            from app.modules.worker import reconcile_run_finished_events

            reconciled = reconcile_run_finished_events()
            if reconciled:
                logger.warning("worker_reconciled_run_finished",
                               count=len(reconciled))
            time.sleep(self.settings.worker_poll_interval)
            return 0
        if status == "error":
            logger.warning("worker_job_error", job_id=outcome.get("job_id"),
                           kind=outcome.get("kind"),
                           disposition=outcome.get("disposition"),
                           error=outcome.get("error"))
        else:
            logger.info("worker_job_done", job_id=outcome.get("job_id"),
                        kind=outcome.get("kind"))
        return 1

    def run_forever(self) -> None:
        logger.info("worker_started", worker_id=self.worker_id,
                    lease_seconds=self.settings.worker_lease_seconds)
        try:
            while self.running:
                self.run_once()
        except KeyboardInterrupt:
            self.stop()


def main() -> None:
    configure_logging()
    worker = Worker()
    signal.signal(signal.SIGINT, worker.stop)
    signal.signal(signal.SIGTERM, worker.stop)
    if hasattr(signal, "SIGBREAK"):
        # Windows 控制台停止事件（CTRL_BREAK_EVENT）映射为 SIGBREAK
        signal.signal(signal.SIGBREAK, worker.stop)
    worker.run_forever()
    logger.info("worker_exited_cleanly")
    sys.exit(0)


if __name__ == "__main__":
    main()
