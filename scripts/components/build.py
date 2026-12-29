"""Run with the isolated worker interpreter. No developer data is copied."""

import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile

HERE = Path(__file__).resolve().parent
MODEL = "https://huggingface.co/Xenova/bge-small-zh-v1.5/resolve/75c43b069aac4d136ba6bc1122f995fedcfd2781/"
PINS = {
    "onnx/model_int8.onnx": "b9837c19ce154ff0726d398ee77abbc03a7faf0476c6f93016c84e531be7ebb5",
    "tokenizer.json": "48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26",
}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def model_file(name, folder):
    path = folder / Path(name).name
    for attempt in range(4):
        if path.exists() and digest(path) == PINS[name]:
            return path
        try:
            with (
                urllib.request.urlopen(MODEL + name, timeout=120) as r,
                path.open("wb") as out,
            ):
                shutil.copyfileobj(r, out)
        except OSError:
            if attempt == 3:
                raise
            time.sleep(2**attempt)
    if digest(path) != PINS[name]:
        raise RuntimeError("模型文件 SHA256 不符")
    return path


def build(work, driver, version):
    directory = work / "components"
    directory.mkdir()
    cache = Path(os.environ.get("RMA_MODEL_CACHE", work / "weights"))
    cache.mkdir(exist_ok=True, parents=True)
    exe = ".exe" if sys.platform == "win32" else ""
    host = "windows-x64" if exe else "macos-" + platform.machine()
    catalog = {}

    def pack(name, label, files):
        output = directory / f"rma-{name}-{host}.zip"
        hashes = {key: digest(p) for key, p in files.items()}
        unique = {}
        with zipfile.ZipFile(
            output, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6
        ) as z:
            for key, path in files.items():
                if hashes[key] not in unique:
                    z.write(path, key)
                    unique[hashes[key]] = key
        catalog[name] = dict(
            version=label,
            asset=output.name,
            size=output.stat().st_size,
            sha256=digest(output),
            files=hashes,
        )
        print("Component:", output.name, output.stat().st_size, flush=True)

    pack(
        "browser",
        version,
        {"node" + exe: driver / ("node" + exe), "LICENSE": driver / "LICENSE"},
    )
    files = {Path(name).name: model_file(name, cache) for name in PINS}
    subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--onedir",
            "--noupx",
            "--name",
            "embed",
            "--distpath",
            str(work / "bin"),
            "--workpath",
            str(work / "obj"),
            "--specpath",
            str(work),
            "--exclude-module",
            "sympy",
            "--exclude-module",
            "huggingface_hub",
            "--exclude-module",
            "torch",
            "--exclude-module",
            "transformers",
            "--exclude-module",
            "onnxruntime.quantization",
            "--exclude-module",
            "onnxruntime.tools",
            str(HERE / "embed.py"),
        ],
        cwd=work,
        check=True,
        timeout=1000,
    )
    # A single-file executable would unpack its native libraries on every query.
    bundle = work / "bin" / "embed"
    for parent, _, entries in os.walk(bundle, followlinks=True):
        for name in entries:
            path = Path(parent) / name
            if not path.resolve().is_relative_to(bundle.resolve()):
                raise RuntimeError("组件存在外部文件引用")
            files[path.relative_to(bundle).as_posix()] = path
    notices = work / "LICENSE"
    with notices.open("w", encoding="utf-8") as out:
        out.write((HERE / "NOTICE.txt").read_text(encoding="utf-8"))
        for package in ["numpy", "onnxruntime", "tokenizers", "packaging"]:
            dist = importlib.metadata.distribution(package)
            out.write(f"\n\n{package} {dist.version}\n")
            for path in dist.files:
                if path.name.lower().startswith(
                    ("license", "thirdpartynotices", "copying")
                ):
                    out.write(
                        path.locate().read_text(encoding="utf-8", errors="replace")
                    )
    files["LICENSE"] = notices
    pack("onnx", "BGE-small-zh 1.5 INT8 · ORT 1.20.1", files)
    (work / "components.json").write_text(
        json.dumps(catalog, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("work", type=Path)
    parser.add_argument("driver", type=Path)
    parser.add_argument("version")
    args = parser.parse_args()
    build(args.work.resolve(), args.driver.resolve(), args.version)
