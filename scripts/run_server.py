"""桌面版后端。Windows 使用绿色包目录，macOS 在用户目录保存数据。"""

import argparse
import asyncio
import multiprocessing
import os
import sys
from pathlib import Path


def mac_workspace(home: Path) -> Path:
    folder = home / "Library" / "Application Support" / "Resume Mass Apply"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    (folder / "data").mkdir(mode=0o700, exist_ok=True)
    return folder


def reserve_workspace(folder: Path):
    import fcntl

    lock = (folder / ".instance").open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.close()
        raise
    return lock


def run_mac(port: int) -> None:
    import uvicorn

    parent = os.getppid()
    ready = Path(os.environ.pop("RMA_LAUNCH_DIR")) / "port"
    os.umask(0o077)
    folder = mac_workspace(Path.home())
    os.chdir(folder)
    try:
        lock = reserve_workspace(folder)
    except BlockingIOError:
        raise SystemExit(73) from None

    class DesktopServer(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets=sockets)
            if self.started:
                actual = self.servers[0].sockets[0].getsockname()[1]
                tmp = ready.with_suffix(".tmp")
                tmp.write_text(str(actual), encoding="ascii")
                tmp.replace(ready)

        async def on_tick(self, counter):
            # 启动器被强制退出时，不留下仍能操作用户数据的孤儿服务。
            if os.getppid() != parent or parent == 1:
                return True
            return await super().on_tick(counter)

    with lock:
        from app.main import app

        config = uvicorn.Config(
            app, host="127.0.0.1", port=port, log_level="warning",
            http="h11", ws="none", lifespan="on",
        )
        asyncio.run(DesktopServer(config).serve())


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    mac = getattr(sys, "frozen", False) and sys.platform == "darwin"
    if not (0 if mac else 1) <= args.port <= 65535:
        parser.error("无效的本地端口")
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    if getattr(sys, "frozen", False):
        os.environ.setdefault("RMA_DEMO_MODE", "auto")
        if mac:
            run_mac(args.port)
            return
        os.chdir(Path(sys.executable).parent)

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
