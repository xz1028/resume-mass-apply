import hashlib
import io
import json
import threading
import time
import zipfile
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.components.manager import ComponentError, Manager, EXE
from app.components import runtime
from app.api.v1 import components
from app.matching.semantic import similarities


def artifact(files):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for name, value in files.items():
            archive.writestr(name, value)
    raw = data.getvalue()
    return dict(
        size=len(raw),
        sha256=hashlib.sha256(raw).hexdigest(),
        asset="local.zip",
        version="test",
        files={
            name: hashlib.sha256(value).hexdigest() for name, value in files.items()
        },
    ), raw


@pytest.fixture
def package(tmp_path, monkeypatch):
    spec, raw = artifact({"embed" + EXE: b"demo", "tokenizer.json": b"test"})
    obj = Manager({"onnx": spec}, tmp_path / "components")
    monkeypatch.setattr(obj, "_chunks", lambda _: iter([raw]))
    return obj


def finish(obj):
    deadline = time.monotonic() + 5
    while obj.items()[0]["progress"] is not None:
        assert time.monotonic() < deadline
        time.sleep(0.01)
    return obj.items()[0]


def test_provision_and_remove(package):
    assert package.state("onnx") == "missing"
    package.change("onnx", "install")
    assert finish(package)["state"] == "ready"
    with package.use("onnx") as folder:
        assert (folder / ("embed" + EXE)).read_bytes() == b"demo"
        with pytest.raises(ComponentError):
            package.change("onnx", "remove")
    package.change("onnx", "disable")
    with pytest.raises(ComponentError):
        with package.use("onnx"):
            pytest.fail("disabled")
    reopened = Manager(package.specs, package.root)
    assert reopened.state("onnx") == "disabled"
    reopened.change("onnx", "enable")
    (folder / "tokenizer.json").write_text("tampered")
    assert reopened.state("onnx") == "repair"
    reopened.change("onnx", "remove")
    assert reopened.state("onnx") == "missing"


def test_failed_download_preserves_previous_install(package, monkeypatch):
    package.change("onnx", "install")
    finish(package)
    bad = b"x" * package.specs["onnx"]["size"]
    monkeypatch.setattr(package, "_chunks", lambda _: iter([bad]))
    package.change("onnx", "install")
    result = finish(package)
    assert result["state"] == "ready" and "校验" in result["error"]
    assert list(package.root.iterdir()) == [package.root / "onnx"]


def test_extraction_never_trusts_paths(package, monkeypatch):
    spec, raw = artifact({"../../escape": b"bad"})
    package.specs["onnx"] = spec
    monkeypatch.setattr(package, "_chunks", lambda _: iter([raw]))
    package.change("onnx", "install")
    assert finish(package)["error"]
    assert not (package.root / "escape").exists()


def test_concurrent_download_and_remote_actions_blocked(package, monkeypatch, client):
    stop = threading.Event()

    def blocked(asset):
        stop.wait(5)
        yield b"x"

    monkeypatch.setattr(package, "_chunks", blocked)
    monkeypatch.setattr(components, "manager", package)
    local = TestClient(
        client.app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 1234)
    )
    url = "/api/v1/components/onnx"
    body = {"action": "install"}
    assert client.post(url, json=body).status_code == 403
    assert (
        local.post(
            url, json=body, headers={"origin": "https://invalid.example"}
        ).status_code
        == 403
    )
    assert local.post(url, json=body).status_code == 200
    try:
        assert local.post(url, json=body).status_code == 409
        assert package.items()[0]["progress"] == 0
    finally:
        stop.set()
    assert finish(package)["error"]


def test_semantic_fallback_and_cache(package, monkeypatch):
    monkeypatch.delenv("RESUME_EMBEDDING_PATH", raising=False)
    monkeypatch.setattr(runtime, "manager", package)
    package.change("onnx", "install")
    finish(package)
    calls = []

    def fake(args, **kwargs):
        calls.append(json.loads(kwargs["input"]))
        assert "synthetic-sensitive-text" not in str(args)
        return SimpleNamespace(stdout=b"[0.77]")

    monkeypatch.setattr(runtime.subprocess, "run", fake)
    runtime._cache.clear()
    for _ in range(2):
        assert similarities("synthetic-sensitive-text", ["PLC"]) == ("onnx", [0.77])
    assert len(calls) == 1
    assert (
        similarities("synthetic-sensitive-text", ["PLC", "AI"])[0]
        == "concepts-fallback"
    )
    package.change("onnx", "disable")
    assert similarities("synthetic-sensitive-text", ["PLC"])[0] == "concepts"
    runtime._cache.clear()


def test_browser_falls_back_without_extra_launch_or_default_profile(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(runtime.settings, "browser_channel_order", ["msedge", "chrome"])
    calls = []

    def launch(**options):
        calls.append(options)
        if options["channel"] == "msedge":
            raise RuntimeError("not installed")
        return "ok"

    pw = SimpleNamespace(chromium=SimpleNamespace(launch_persistent_context=launch))
    assert runtime.launch_local(pw, headless=False, profile=tmp_path) == (
        "chrome",
        "ok",
    )
    assert [c["channel"] for c in calls] == ["msedge", "chrome"]
    assert all(c["user_data_dir"] == str(tmp_path) for c in calls)
