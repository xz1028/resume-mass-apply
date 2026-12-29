"""Build and verify a native macOS DMG on a matching Mac host."""

import argparse
import platform
import plistlib
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

from build_release import (
    LIMIT,
    ROOT,
    SERVER,
    digest,
    export_components,
    run,
    run_pyinstaller,
    smoke_test,
)

APP = "Resume Mass Apply.app"
LAUNCHER = "ResumeMassApply"
SWIFT = ROOT / "scripts" / "macos"


def command(*args):
    subprocess.run(args, check=True, timeout=600)


def verify_bundle(bundle: Path, arch: str, version: str) -> Path:
    contents = bundle / "Contents"
    command("codesign", "--verify", "--deep", "--strict", "--verbose=1", bundle)
    info = plistlib.loads((contents / "Info.plist").read_bytes())
    if (
        info["CFBundleExecutable"] != LAUNCHER
        or info["CFBundleShortVersionString"] != version
    ):
        raise RuntimeError("启动器或应用版本不匹配")
    for name in (LAUNCHER, SERVER):
        executable = contents / "MacOS" / name
        actual = subprocess.check_output(
            ["lipo", "-archs", executable], text=True
        ).strip()
        if actual != arch:
            raise RuntimeError(f"{name} 的实际架构 {actual} 与 {arch} 不符")
        print(f"{name}: {actual}", flush=True)
    for path in contents.rglob("*"):
        if path.name in {"secret.key", ".env", "__pycache__"} or path.suffix in {
            ".db",
            ".log",
        }:
            raise RuntimeError(f"发现运行数据 {path.name}")
    return contents / "MacOS" / LAUNCHER


def add_launcher(bundle: Path, work: Path, arch: str) -> None:
    contents = bundle / "Contents"
    cache = work / "swift-cache"
    launcher = contents / "MacOS" / LAUNCHER
    command(
        "swiftc",
        "-module-cache-path",
        cache,
        "-target",
        f"{arch}-apple-macosx15.0",
        "-O",
        SWIFT / "Launcher.swift",
        "-o",
        launcher,
    )
    iconset = work / "App.iconset"
    iconset.mkdir()
    command("swift", "-module-cache-path", cache, SWIFT / "Icon.swift", iconset)
    plist = contents / "Info.plist"
    info = plistlib.loads(plist.read_bytes())
    command(
        "iconutil",
        "-c",
        "icns",
        iconset,
        "-o",
        contents / "Resources" / info["CFBundleIconFile"],
    )
    info["CFBundleExecutable"] = LAUNCHER
    plist.write_bytes(plistlib.dumps(info))
    # PyInstaller's original main executable was signed against the old Info.plist.
    for target in (contents / "MacOS" / SERVER, launcher, bundle):
        command("codesign", "--force", "--sign", "-", target)


def make_image(bundle: Path, work: Path, name: str) -> Path:
    stage = work / "image"
    stage.mkdir()
    bundle.rename(stage / APP)
    (stage / "Applications").symlink_to("/Applications", target_is_directory=True)
    for source in [
        "LICENSE",
        "NOTICE",
        "docs/user-guide.md",
        "docs/licenses/THIRD_PARTY.md",
    ]:
        shutil.copy2(ROOT / source, stage)
    image = work / name
    command(
        "hdiutil",
        "create",
        "-ov",
        "-format",
        "UDZO",
        "-fs",
        "HFS+",
        "-volname",
        "Resume Mass Apply",
        "-srcfolder",
        stage,
        image,
    )
    command("hdiutil", "verify", image)
    if image.stat().st_size > LIMIT:
        raise RuntimeError("DMG 超过 60 MiB")
    return image


def install_copy(image: Path, work: Path) -> Path:
    mount = work / "mount"
    mount.mkdir()
    installed = work / "安装 测试" / APP
    installed.parent.mkdir()
    command("hdiutil", "attach", "-readonly", "-nobrowse", "-mountpoint", mount, image)
    try:
        if (mount / "Applications").readlink() != Path("/Applications"):
            raise RuntimeError("缺少 Applications 安装快捷方式")
        command("ditto", mount / APP, installed)
    finally:
        command("hdiutil", "detach", mount)
    return installed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--arch", choices=("arm64", "x86_64"), default=platform.machine()
    )
    parser.add_argument("--output-dir", type=Path, default=ROOT / "release")
    parser.add_argument(
        "--with-menu",
        action="store_true",
        help="同时启动系统菜单栏，需已登录的图形桌面",
    )
    args = parser.parse_args()
    if sys.platform != "darwin" or args.arch != platform.machine():
        parser.error("请在对应架构的 Mac 上使用同架构 Python 构建")
    version = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"][
        "version"
    ]
    name = f"resume-mass-apply-{version}-macos-{args.arch}.dmg"
    output = args.output_dir.resolve()
    if (output / name).exists() or (output / (name + ".sha256")).exists():
        parser.error("已存在同版本产物，请指定新的 --output-dir")
    run("pytest", "-q", timeout=1200)
    with tempfile.TemporaryDirectory(prefix="rma-") as temp:
        work = Path(temp)
        bundle = run_pyinstaller(work).parent / APP
        add_launcher(bundle, work, args.arch)
        image = make_image(bundle, work, name)
        installed = install_copy(image, work)
        home = work / "测试 用户"
        launcher = verify_bundle(installed, args.arch, version)
        smoke_test(
            launcher, components=work / "components", mac_home=home, menu=args.with_menu
        )
        secret = home / "Library/Application Support/Resume Mass Apply/data/secret.key"
        original = digest(secret)
        (home / "ready").rename(home / "first-start")
        smoke_test(launcher, mac_home=home, menu=args.with_menu)
        if digest(secret) != original:
            raise RuntimeError("重启后密钥不一致")
        command("codesign", "--verify", "--deep", "--strict", installed)
        checksum = f"{digest(image)}  {name}\n"
        output.mkdir(exist_ok=True, parents=True)
        export_components(work, output)
        with image.open("rb") as src, (output / name).open("xb") as dst:
            shutil.copyfileobj(src, dst)
        with (output / (name + ".sha256")).open("x", encoding="ascii") as stream:
            stream.write(checksum)
        print(checksum, flush=True)


if __name__ == "__main__":
    main()
