"""Worker 进程入口：无公开 HTTP 入口，通过 MySQL 任务表领取任务。

P02 前为最小循环：领取任务表中的待办任务（表由迁移创建）并记录心跳，
证明“启动并正常退出”。真实任务执行在 P02 实现。
"""

from __future__ import annotations

import signal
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

    def stop(self, *_args) -> None:
        logger.info("worker_stop_requested")
        self.running = False

    def run_once(self) -> int:
        """单次轮询；返回处理条数。P02 接入真实任务领取。"""
        time.sleep(self.settings.worker_poll_interval)
        return 0

    def run_forever(self) -> None:
        logger.info("worker_started", lease_seconds=self.settings.worker_lease_seconds)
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
