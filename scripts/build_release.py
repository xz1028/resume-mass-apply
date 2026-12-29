"""Windows x64 一键构建。完整测试、临时构建、解压核验后才输出发布文件。"""

import argparse
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import tomllib
import zipfile
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
DIST_NAME = "resume-mass-apply-green"
SERVER = "resume-mass-apply-server"
ARCHIVE = f"{DIST_NAME}.zip"
CHECKSUMS = "SHA256SUMS.txt"
NOTES = "RELEASE_NOTES.txt"
LIMIT = 60 * 1024 * 1024
ENCODING = {"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
REQUIRED = [
    "LICENSE",
    "NOTICE",
    "docs/licenses/THIRD_PARTY.md",
    "docs/user-guide.md",
    "docs/release-checklist.md",
    "scripts/run_server.py",
    "scripts/release.spec",
    "scripts/templates/start_release.bat",
]


def run(*args: str, timeout=1800, **env) -> None:
    subprocess.run(
        [sys.executable, "-m", *args],
        cwd=ROOT,
        check=True,
        env={**os.environ, **ENCODING, **env},
        timeout=timeout,
    )


def run_pyinstaller(work: Path) -> Path:
    import importlib.metadata
    import playwright

    env = Path(os.getenv("RMA_WORKER_ENV", ROOT / ".worker-venv"))
    python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    subprocess.run(
        [
            str(python),
            str(ROOT / "scripts/components/build.py"),
            str(work),
            str(Path(playwright.__file__).parent / "driver"),
            importlib.metadata.version("playwright"),
        ],
        check=True,
        timeout=1800,
        env={
            **os.environ,
            **ENCODING,
            "PYINSTALLER_CONFIG_DIR": str(work / "worker-cache"),
        },
    )
    print("正在构建独立运行目录", flush=True)
    run(
        "PyInstaller",
        "scripts/release.spec",
        "--distpath",
        str(work / "dist"),
        "--workpath",
        str(work / "build"),
        PYINSTALLER_CONFIG_DIR=str(work / "cache"),
        RMA_PINNED_CATALOG=str(work / "components.json"),
    )
    return work / "dist" / SERVER


def assemble_package(dist: Path, version: str) -> Path:
    pkg = dist.rename(dist.with_name(DIST_NAME))
    for name in (
        "LICENSE",
        "NOTICE",
        "docs/licenses/THIRD_PARTY.md",
        "docs/user-guide.md",
    ):
        shutil.copy2(ROOT / name, pkg / Path(name).name)
    launcher = (ROOT / "scripts/templates/start_release.bat").read_text(
        encoding="utf-8"
    )
    (pkg / "start.bat").write_text(launcher, encoding="utf-8", newline="\r\n")
    (pkg / "data").mkdir()
    notes = f"""简历智能投递 {version} · Windows x64 绿色包

请先核对 SHA256SUMS.txt，再解压整个 ZIP 到可写目录。双击 start.bat，
等待浏览器打开 http://127.0.0.1:8000/ 。无需单独安装 Python。
启动失败时可查看 data/server.log。请勿将日志、简历或 data 目录对外分享。

首次启动使用演示数据。可在页面查看岗位决策、简历版本、依据和缺口。
退出演示后再导入个人简历。更新前请关闭程序并备份整个 data 目录。

核心包支持本地规则评分和按需配置的 AI 工作流。可在“组件管理”下载
ONNX 本地语义匹配和浏览器驱动。浏览器驱动需要本机已安装 Edge 或 Chrome。
沟通和已发消息不代表简历已提交。待核实记录请先到对应平台确认。

使用说明见 user-guide.md，许可证及第三方声明见 LICENSE、NOTICE、THIRD_PARTY.md。
"""
    (pkg / NOTES).write_text(notes, encoding="utf-8")
    return pkg


def digest(archive: Path) -> str:
    with archive.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def package_zip(pkg: Path, stage: Path) -> None:
    stage.mkdir()
    archive = stage / ARCHIVE
    files = sorted(path for path in pkg.rglob("*") if path.is_file())
    total = sum(path.stat().st_size for path in files)
    if total > 300 * 1024**2:
        largest = sorted(files, key=lambda path: path.stat().st_size, reverse=True)[:10]
        for path in largest:
            print(path.relative_to(pkg), path.stat().st_size)
        raise RuntimeError(f"解压体积超过 300 MiB，实际 {total / 2**20:.1f} MiB")
    with zipfile.ZipFile(archive, "x", zipfile.ZIP_DEFLATED, compresslevel=6) as bundle:
        bundle.mkdir(f"{DIST_NAME}/data/")
        for path in files:
            bundle.write(path, path.relative_to(pkg.parent))
    if archive.stat().st_size > LIMIT:
        raise RuntimeError("压缩包超过 60 MiB")
    print(
        f"解压后 {total / 2**20:.1f} MiB，压缩后 {archive.stat().st_size / 2**20:.1f} MiB"
    )
    shutil.copy2(pkg / NOTES, stage / NOTES)
    (stage / CHECKSUMS).write_text(f"{digest(archive)}  {ARCHIVE}\n", encoding="ascii")


def check_package(stage: Path, work: Path) -> Path:
    archive = stage / ARCHIVE
    checksum = (stage / CHECKSUMS).read_text(encoding="ascii").strip()
    if checksum != f"{digest(archive)}  {ARCHIVE}":
        raise RuntimeError("ZIP 的 SHA256 与校验表不符")
    print(checksum, flush=True)
    with zipfile.ZipFile(archive) as bundle:
        bundle.extractall(work)
    pkg = work / DIST_NAME
    for name in (
        f"{SERVER}.exe",
        "start.bat",
        "LICENSE",
        "NOTICE",
        "THIRD_PARTY.md",
        NOTES,
        "_internal/app/static/index.html",
        "_internal/app/static/js/main.js",
        "_internal/app/ai/matching/eval_cases.json",
    ):
        if not (pkg / name).is_file():
            raise RuntimeError(f"压缩包缺少 {name}")
    if any((pkg / "data").iterdir()):
        raise RuntimeError("发布包中出现运行数据")
    for path in pkg.rglob("*"):
        if path.name in {"__pycache__", ".env", "secret.key"} or path.suffix in {
            ".db",
            ".log",
        }:
            raise RuntimeError(f"压缩包中出现非发布文件 {path.relative_to(pkg)}")
    return pkg


def export_components(work, output):
    for path in (work / "components").glob("*.zip"):
        with path.open("rb") as source, (output / path.name).open("xb") as target:
            shutil.copyfileobj(source, target)


def verify_components(fetch):
    api = "/api/v1/components"

    def read(name):
        return next(i for i in json.loads(fetch(api))["items"] if i["name"] == name)

    for name in ("onnx", "browser"):

        def call(action):
            return json.loads(fetch(api + "/" + name, {"action": action}, timeout=150))

        if read(name)["state"] != "missing":
            raise RuntimeError("桌面包应默认不安装可选组件")
        call("install")
        deadline = time.monotonic() + 90
        while read(name)["progress"] is not None and time.monotonic() < deadline:
            time.sleep(0.2)
        item = read(name)
        if item["state"] != "ready":
            raise RuntimeError(f"安装失败 {item}")
        print(call("test")["message"], flush=True)
        if name == "onnx":
            first = json.loads(
                fetch("/api/v1/decisions?query=Python&page_size=1", timeout=150)
            )["items"][0]
            if first["semantic_backend"] != "onnx":
                raise RuntimeError("选岗没有使用 ONNX")
        call("disable")
        if read(name)["state"] != "disabled":
            raise RuntimeError("无法停用")
        call("enable")
        call("remove")
        if read(name)["state"] != "missing":
            raise RuntimeError("卸载不完整")


def smoke_test(
    executable: Path,
    *,
    components: Path | None = None,
    mac_home: Path | None = None,
    menu: bool = False,
) -> None:
    """只在新解压的目录内运行。使用全新数据库，不读取开发环境的配置。"""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    client = build_opener(ProxyHandler({}))

    def fetch(path, body=None, timeout=60):
        request = Request(base + path)
        if body is not None:
            request.add_header("Content-Type", "application/json")
            request.data = json.dumps(body).encode("utf-8")
        with client.open(request, timeout=timeout) as response:
            return response.read()

    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(
            ("RMA_", "LANGCHAIN_", "LANGSMITH_", "RESUME_", "PYTHON")
        )
    }
    env.update(ENCODING, RMA_DEMO_MODE="auto", RMA_NOTIFICATION_ENABLED="false")
    if components:
        env["RMA_COMPONENT_OFFLINE_DIR"] = str(components)
    args = [str(executable), f"--port={port}"]
    if mac_home is not None:
        mac_home.mkdir(parents=True, exist_ok=True)
        env["RMA_VERIFY_HOME"] = str(mac_home)
        args = [str(executable), "--verify"]
        if menu:
            args.append("--with-menu")
        ready = mac_home / "ready"
        if ready.exists():
            raise RuntimeError("启动测试需使用新就绪标识")
    process = subprocess.Popen(
        args,
        cwd=executable.parent,
        env=env,
    )
    try:
        deadline = time.monotonic() + 90
        while True:
            if process.poll() is not None:
                raise RuntimeError(f"程序提前退出，返回码 {process.returncode}")
            if mac_home is not None:
                if not ready.is_file():
                    if time.monotonic() >= deadline:
                        raise RuntimeError("等待菜单栏启动器就绪超时")
                    time.sleep(0.2)
                    continue
                port = int(ready.read_text(encoding="ascii"))
                base = f"http://127.0.0.1:{port}"
            try:
                if json.loads(fetch("/health", timeout=2)) == {"status": "ok"}:
                    break
            except OSError:
                pass
            if time.monotonic() >= deadline:
                raise RuntimeError("等待程序启动超时")
            time.sleep(0.5)
        if b"<html" not in fetch("/").lower() or not fetch("/js/main.js"):
            raise RuntimeError("打包后的静态页面不可用")
        if not json.loads(fetch("/api/v1/demo-mode"))["active"]:
            raise RuntimeError("首启演示数据未注入")
        board = json.loads(fetch("/api/v1/decisions?page_size=1"))
        if not board["items"] or not board["total"]:
            raise RuntimeError("决策列表为空")
        first = board["items"][0]
        pair = {key: first[key] for key in ("position_id", "resume_id")}
        # 全新演示库没有 AI 配置，执行图应只走本地关闭分支。
        result = json.loads(fetch("/api/v1/decisions/rerank", {"pairs": [pair]}))[
            "items"
        ][0]
        if result["status"] != "fallback" or not result.get("run_id"):
            raise RuntimeError("LangGraph 未完成本地降级流程")
        if components:
            verify_components(fetch)
        print(
            f"打包程序验证通过，演示决策列表共 {board['total']} 组，AI 关闭分支已执行"
        )
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)
                raise RuntimeError("应用未正常退出") from None
    if mac_home is not None:
        db = (
            mac_home
            / "Library/Application Support/Resume Mass Apply/data/resume_mass_apply.db"
        )
        if not db.is_file() or process.returncode != 0:
            raise RuntimeError("macOS 用户数据库或退出状态异常")
        with socket.socket() as probe:
            probe.settimeout(2)
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                raise RuntimeError("退出应用后，后端仍在运行")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "release")
    args = parser.parse_args()
    if sys.platform != "win32" or sys.maxsize <= 2**32:
        parser.error("Windows x64 绿色包需要在 64 位 Windows Python 中构建")
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]["version"]
    output = args.output_dir.resolve()
    if output.exists() and any(output.iterdir()):
        parser.error("输出目录非空。请使用 --output-dir 指定新目录，原构建已保留")
    missing = [name for name in REQUIRED if not (ROOT / name).is_file()]
    if missing:
        parser.error(f"缺少构建输入 {missing}")
    print(f"正在执行 {version} 发布前全量测试", flush=True)
    run("pytest", "-q", timeout=1200)
    with tempfile.TemporaryDirectory(prefix="rma-") as temp:
        work = Path(temp)
        pkg = assemble_package(run_pyinstaller(work), version)
        stage = work / "artifacts"
        package_zip(pkg, stage)
        unpacked = check_package(stage, work / "解压 验证")
        smoke_test(unpacked / f"{SERVER}.exe", components=work / "components")
        output.mkdir(parents=True, exist_ok=True)
        export_components(work, output)
        for name in (ARCHIVE, CHECKSUMS, NOTES):
            with (
                (stage / name).open("rb") as source,
                (output / name).open("xb") as target,
            ):
                shutil.copyfileobj(source, target)
    print(f"构建完成，发布文件位于 {output}")


if __name__ == "__main__":
    main()
