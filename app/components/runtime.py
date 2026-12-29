"""Local component execution. User documents stay in memory and go through stdin only."""

import hashlib
import json
import os
import subprocess
import threading
from contextlib import contextmanager

from app.components.manager import EXE, ComponentError, manager
from app.config import settings

_inference = threading.Lock()
_cache = {}


def onnx_scores(resume, jobs):
    with manager.use("onnx") as folder, _inference:
        payload = json.dumps(
            {"resume": resume[:6000], "jobs": [j[:6000] for j in jobs]},
            ensure_ascii=False,
        ).encode("utf-8")
        key = hashlib.sha256(payload).digest()
        if key in _cache:
            return _cache[key]
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("RMA_", "PYTHON", "_PYI_"))
        }
        env.update(
            PYINSTALLER_RESET_ENVIRONMENT="1",
            OPENBLAS_NUM_THREADS="1",
            TOKENIZERS_PARALLELISM="false",
        )
        raw = subprocess.run(
            [str((folder / ("embed" + EXE)).resolve())],
            input=payload,
            cwd=folder,
            env=env,
            capture_output=True,
            check=True,
            timeout=75,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        scores = json.loads(raw.stdout)
        if (
            not isinstance(scores, list)
            or len(scores) != len(jobs)
            or not all(type(x) in (int, float) and 0 <= x <= 1 for x in scores)
        ):
            raise ComponentError("本地模型返回异常")
        if len(_cache) >= 12:
            _cache.pop(next(iter(_cache)))
        _cache[key] = scores
        return scores


@contextmanager
def driver():
    """Only managed binaries or the source environment's Playwright installation."""
    from playwright.sync_api import sync_playwright

    with manager.use("browser") as folder:
        if folder is not None:
            os.environ["PLAYWRIGHT_NODEJS_PATH"] = str(
                (folder / ("node" + EXE)).resolve()
            )
        with sync_playwright() as pw:
            yield pw


def launch_local(pw, *, headless, profile=None):
    for channel in settings.browser_channel_order:
        if channel not in ("msedge", "chrome"):
            continue
        try:
            if profile is not None:
                context = pw.chromium.launch_persistent_context(
                    user_data_dir=str(profile), headless=headless, channel=channel
                )
                return channel, context
            return channel, pw.chromium.launch(headless=headless, channel=channel)
        except Exception:
            continue
    raise ComponentError("未能启动本机 Edge 或 Chrome，请安装其中之一或检查浏览器策略")


def probe(name):
    if name == "onnx":
        values = onnx_scores(
            "熟悉PLC编程和工业自动化控制系统", ["工业自动化PLC工程师", "餐饮服务员"]
        )
        if values[0] <= values[1]:
            raise ComponentError("模型语义自检未通过")
        return "BGE 中文模型离线推理通过"
    with driver() as pw:
        channel, browser = launch_local(pw, headless=True)
        try:
            page = browser.new_page()
            page.set_content("<title>RMA</title>")
            if page.title() != "RMA":
                raise ComponentError("浏览器自检未通过")
        finally:
            browser.close()
        return (
            "Microsoft Edge" if channel == "msedge" else "Google Chrome"
        ) + " 本机复用通过"
