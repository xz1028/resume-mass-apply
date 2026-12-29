"""Install only the artifacts pinned by this build, outside the application bundle."""

import hashlib
import json
import os
import shutil
import stat
import sys
import tempfile
import threading
import zipfile
from contextlib import contextmanager
from pathlib import Path

import httpx

from app import __version__
from app.config import settings

BASE = f"https://github.com/xz1028/resume-mass-apply/releases/download/v{__version__}/"
NAMES = ("onnx", "browser")
EXE = ".exe" if sys.platform == "win32" else ""


def checksum(path):
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def catalog():
    path = Path(__file__).with_name("components.json")
    if not getattr(sys, "frozen", False):
        path = Path(os.environ.get("RMA_COMPONENT_CATALOG", "build/components.json"))
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


class ComponentError(Exception):
    pass


class Manager:
    def __init__(self, specs, root=None):
        self.specs = specs
        self._root = root
        self._lock = threading.RLock()
        self._users = dict.fromkeys(NAMES, 0)
        self._progress = {}
        self._errors = {}
        self._verified = {}

    @property
    def root(self):
        return self._root or settings.resume_storage_dir.parent / "components"

    def _check(self, name, folder):
        files = self.specs[name]["files"]
        paths = list(folder.rglob("*"))
        if folder.is_symlink() or any(p.is_symlink() for p in paths):
            raise ComponentError("不支持符号链接")
        if {p.relative_to(folder).as_posix() for p in paths if p.is_file()} != set(
            files
        ):
            raise ComponentError("组件目录与清单不符")
        stamps = []
        for key in files:
            file = folder / key
            info = file.lstat()
            if not stat.S_ISREG(info.st_mode):
                raise ComponentError("组件文件类型异常")
            stamps.append(
                (info.st_ino, info.st_ctime_ns, info.st_mtime_ns, info.st_size)
            )
        if self._verified.get(name) != (folder, stamps):
            for key, expected in files.items():
                if checksum(folder / key) != expected:
                    raise ComponentError("文件校验失败，请重新安装")
            self._verified[name] = (folder, stamps)

    def state(self, name):
        with self._lock:
            if name not in self.specs:
                return (
                    "source"
                    if name == "browser" and not getattr(sys, "frozen", False)
                    else "unsupported"
                )
            folder = self.root / name
            if not folder.exists():
                return "missing"
            try:
                self._check(name, folder)
            except (OSError, ComponentError):
                return "repair"
            return "disabled" if (self.root / (name + ".off")).exists() else "ready"

    def items(self):
        with self._lock:
            result = []
            for name in NAMES:
                spec = self.specs.get(name, {})
                folder = self.root / name
                size = 0
                if folder.is_dir() and not folder.is_symlink():
                    unique = {}
                    for p in folder.rglob("*"):
                        if p.is_file() and not p.is_symlink():
                            info = p.stat()
                            unique[(info.st_dev, info.st_ino)] = info.st_size
                    size = sum(unique.values())
                result.append(
                    dict(
                        name=name,
                        state=self.state(name),
                        version=spec.get("version"),
                        size=spec.get("size"),
                        installed_bytes=size,
                        progress=self._progress.get(name),
                        error=self._errors.get(name),
                        busy=bool(self._users[name]),
                    )
                )
            return result

    @contextmanager
    def use(self, name):
        with self._lock:
            state = self.state(name)
            if state not in ("ready", "source") or name in self._progress:
                raise ComponentError("组件尚未就绪")
            self._users[name] += 1
        try:
            yield self.root / name if state == "ready" else None
        finally:
            with self._lock:
                self._users[name] -= 1

    def change(self, name, action):
        with self._lock:
            if name not in self.specs:
                raise ComponentError("此环境未配置桌面组件清单")
            if name in self._progress or self._users[name]:
                raise ComponentError("组件正在使用，请稍后重试")
            self._errors.pop(name, None)
            self.root.mkdir(mode=0o700, exist_ok=True, parents=True)
            if self.root.is_symlink() or (self.root / name).is_symlink():
                raise ComponentError("组件目录不能是符号链接")
            off = self.root / (name + ".off")
            if action == "install":
                self._progress[name] = 0
                threading.Thread(
                    target=self._install, args=(name,), daemon=True
                ).start()
            elif action == "remove":
                if (self.root / name).exists():
                    shutil.rmtree(self.root / name)
                off.unlink(missing_ok=True)
                self._verified.pop(name, None)
            elif action in ("disable", "enable") and self.state(name) in (
                "ready",
                "disabled",
            ):
                if action == "disable":
                    off.touch(mode=0o600)
                else:
                    off.unlink(missing_ok=True)
            else:
                raise ComponentError("请先安装或修复组件")

    def _chunks(self, asset):
        # Optional offline folder is process configuration, never a request parameter.
        local = os.getenv("RMA_COMPONENT_OFFLINE_DIR")
        if local:
            with (Path(local) / asset).open("rb") as source:
                yield from iter(lambda: source.read(256 * 1024), b"")
            return
        with httpx.stream("GET", BASE + asset, follow_redirects=True, timeout=45) as r:
            r.raise_for_status()
            if r.url.scheme != "https":
                raise ComponentError("下载地址必须使用 HTTPS")
            yield from r.iter_bytes(256 * 1024)

    def _install(self, name):
        try:
            spec = self.specs[name]
            with tempfile.TemporaryDirectory(dir=self.root, prefix=".install-") as work:
                dest = Path(work) / "download.zip"
                with dest.open("xb") as out:
                    for chunk in self._chunks(spec["asset"]):
                        if out.tell() + len(chunk) > spec["size"]:
                            raise ComponentError("下载大小异常")
                        out.write(chunk)
                        with self._lock:
                            self._progress[name] = out.tell()
                if (
                    dest.stat().st_size != spec["size"]
                    or checksum(dest) != spec["sha256"]
                ):
                    raise ComponentError("下载校验失败，请重试")
                stage = Path(work) / "new"
                stage.mkdir()
                with zipfile.ZipFile(dest) as z:
                    # The embedded manifest, not a ZIP entry, chooses every output path.
                    unique = {}
                    for key, digest in spec["files"].items():
                        if (
                            not key
                            or any(part in ("", ".", "..") for part in key.split("/"))
                            or "\\" in key
                            or ":" in key
                        ):
                            raise ComponentError("无效组件文件")
                        unique.setdefault(digest, key)
                    if sorted(z.namelist()) != sorted(unique.values()):
                        raise ComponentError("压缩包内容与清单不符")
                    for key, digest in spec["files"].items():
                        target = stage / key
                        target.parent.mkdir(parents=True, exist_ok=True)
                        if unique[digest] != key:
                            try:
                                os.link(stage / unique[digest], target)
                            except OSError:
                                shutil.copyfile(stage / unique[digest], target)
                        else:
                            if z.getinfo(key).file_size > 300 * 1024**2:
                                raise ComponentError("组件文件过大")
                            with z.open(key) as src, target.open("xb") as dst:
                                shutil.copyfileobj(src, dst)
                        if key in ("node" + EXE, "embed" + EXE):
                            target.chmod(0o700)
                with self._lock:
                    self._check(name, stage)
                    current = self.root / name
                    backup = Path(work) / "old"
                    if current.exists():
                        current.rename(backup)
                    try:
                        stage.rename(current)
                    except OSError:
                        if backup.exists():
                            backup.rename(current)
                        raise
                    (self.root / (name + ".off")).unlink(missing_ok=True)
        except Exception as exc:
            message = (
                str(exc)
                if isinstance(exc, ComponentError)
                else "安装失败，请检查网络、可用空间或离线包后重试"
            )
            with self._lock:
                self._errors[name] = message
        finally:
            with self._lock:
                self._progress.pop(name, None)


manager = Manager(catalog())
