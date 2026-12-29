# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 6 onedir。只收集声明的应用资源，不复制运行数据或本机模型。"""

import os
import platform
import sys
import tomllib
from pathlib import Path

from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_submodules,
    copy_metadata,
)

root = Path(SPECPATH).parent
datas = [
    (os.environ['RMA_PINNED_CATALOG'], 'app/components'),
    (str(root / "app/platforms/demo_data/resume.pdf"), "app/platforms/demo_data"),
    (str(root / "app" / "static"), "app/static"),
    (str(root / "app" / "ai" / "matching" / "eval_cases.json"), "app/ai/matching"),
]
for name in ("companies", "city_salary", "industry_roles"):
    datas.append(
        (
            str(root / "app/platforms/demo_data" / f"{name}.json"),
            "app/platforms/demo_data",
        )
    )

# APScheduler 根据 entry_points 加载触发器，LangChain 的多个入口使用惰性导入。
for distribution in (
    "APScheduler",
    "langgraph",
    "langgraph-checkpoint",
    "langgraph-sdk",
    "langgraph-prebuilt",
    "langchain-core",
    "langsmith",
):
    datas += copy_metadata(distribution)

datas += collect_data_files("docx")
datas += collect_data_files("langchain_core")
hiddenimports = [
    "app.ai.matching.workflow",
    "apscheduler.triggers.interval",
    "apscheduler.executors.pool",
    "apscheduler.jobstores.memory",
    "uvicorn.loops.asyncio",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.lifespan.on",
    "sqlalchemy.dialects.sqlite.pysqlite",
]
for package in ("langgraph", "langchain_core", "apscheduler.triggers"):
    hiddenimports += collect_submodules(package)

a = Analysis(
    [str(root / "scripts" / "run_server.py")],
    pathex=[str(root)],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=[
        "tokenizers",
        "sentence_transformers",
        "torch",
        "transformers",
        "fitz", "pymupdf", "pymupdf_layout",
        "pymupdf4llm",
        "onnxruntime",
        "numpy",
        "scipy",
        "PIL",
        "pytest",
        "pytest_asyncio",
    ],
)
# Keep the Python client and version-matched JS. The separate verified
# component supplies the Node executable via PLAYWRIGHT_NODEJS_PATH.
def core_only(entries):
    return [e for e in entries if Path(e[0]).name.lower() not in ("node", "node.exe")
            and ".local-browsers" not in e[0]]
a.datas = core_only(a.datas)
a.binaries = core_only(a.binaries)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="resume-mass-apply-server",
    console=True,
    target_arch=platform.machine() if sys.platform == "darwin" else None,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="resume-mass-apply-server", upx=False)

if sys.platform == "darwin":
    version = tomllib.loads((root / "pyproject.toml").read_text("utf-8"))["project"]["version"]
    bundle = BUNDLE(
        coll,
        name="Resume Mass Apply.app",
        bundle_identifier="io.github.xz1028.ResumeMassApply",
        version=version,
        info_plist={
            "CFBundleDisplayName": "简历智能投递",
            "CFBundleVersion": version,
            "LSMinimumSystemVersion": "15.0",
            "LSBackgroundOnly": False,
            "LSUIElement": True,
            "NSHighResolutionCapable": True,
        },
    )
