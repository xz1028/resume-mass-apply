"""绿色包运行入口。只监听本机，并将运行数据写入可执行文件旁的 data。"""

import argparse
import multiprocessing
import os
import sys
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("端口须在 1 到 65535 之间")
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    if getattr(sys, "frozen", False):
        os.chdir(Path(sys.executable).parent)
        os.environ.setdefault("RMA_DEMO_MODE", "auto")

    import uvicorn

    from app.main import app

    uvicorn.run(
        app,
        host="127.0.0.1",
        port=args.port,
        log_level="warning",
        loop="asyncio",
        http="h11",
        ws="none",
        lifespan="on",
    )


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
