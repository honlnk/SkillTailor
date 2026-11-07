"""快速门禁的进程级外部访问保护，须在导入任何项目测试前启用。"""

from __future__ import annotations

import os
import pathlib
import sys


def install() -> None:
    root = pathlib.Path(__file__).resolve().parents[2]

    def audit(event, args):
        if event == "open" and args and isinstance(args[0], (str, bytes, os.PathLike)):
            path = pathlib.Path(os.fsdecode(args[0]))
            if path.parent == root and path.name.startswith(".env"):
                raise RuntimeError(f"快速门禁禁止读取项目凭据文件：{path.name}")
        if event == "socket.connect":
            frame = sys._getframe(1)
            while frame is not None:
                if (frame.f_code.co_name == "socketpair"
                        and pathlib.Path(frame.f_code.co_filename).name == "socket.py"):
                    return
                frame = frame.f_back
            raise RuntimeError("快速门禁禁止建立网络连接")

    sys.addaudithook(audit)
