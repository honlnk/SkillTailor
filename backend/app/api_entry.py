"""API 进程入口：uvicorn app.api_entry:app"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import uvicorn

from app.infrastructure.config import get_settings
from app.main import create_app

app = create_app(process="api")


def main() -> None:
    settings = get_settings()
    uvicorn.run(
        "app.api_entry:app",
        host=settings.api_host,
        port=settings.api_port,
        log_config=None,
        reload=False,
    )


if __name__ == "__main__":
    main()
