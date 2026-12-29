"""Exercise only a new, offline demo database in a temporary directory. Needs local Chrome or Edge."""

import asyncio
import io
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import build_opener, ProxyHandler

from docx import Document
from playwright.async_api import async_playwright, expect


async def check(url, folder, w, h):
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel=os.environ.get("RMA_TEST_BROWSER","chrome"), headless=True)
        errors = []
        page = await browser.new_page(
            viewport={"width": w, "height": h}, reduced_motion="reduce"
        )
        page.set_default_timeout(30000)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on(
            "request",
            lambda r: errors.append(r.url)
            if "/matching-tasks" in r.url
            or "greetings/prepare" in r.url
            or not r.url.startswith(url)
            else None,
        )
        cv = Document()
        cv.add_paragraph(
            "Python、FastAPI 与 SQL 服务，Docker 部署，3年经验，测试用合成简历。"
        )
        stream = io.BytesIO()
        cv.save(stream)
        r = await page.request.post(
            url + "/api/v1/resumes",
            multipart={
                "file": {
                    "name": "后端开发.docx",
                    "mimeType": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    "buffer": stream.getvalue(),
                }
            },
        )
        assert r.ok
        r = await page.request.put(
            url + "/api/v1/profile",
            data={
                "user_id": "local_user",
                "contact": {"email": "demo@example.com"},
                "intention": {},
            },
        )
        assert r.ok
        await page.goto(url)
        await page.locator(".home .job-row").first.wait_for()
        await page.locator(".home-stats button").first.click()
        await expect(page.get_by_label("记录起始日期")).not_to_have_value("")
        await page.goto(url + "/#/home")
        await page.locator(".home .job-row").first.wait_for()

        async def snap(name):
            await page.wait_for_timeout(350)
            await page.screenshot(path=folder / f"{name}{w}.png")
            assert await page.evaluate(
                "document.documentElement.scrollWidth <= window.innerWidth"
            ), name

        async def button(name):
            await page.get_by_role("button", name=name, exact=True).first.click()

        async def theme(name, expected):
            if w <= 1020:
                await page.locator(".nav-toggle").click()
            await button(name)
            await expect(page.locator("html")).to_have_attribute("data-theme", expected)
            await expect(page.get_by_role("button", name=name, exact=True)).to_be_enabled()
            if w <= 1020:
                await page.locator(".nav-toggle").click()

        await page.emulate_media(color_scheme="light")
        await snap("home")
        await theme("深色", "dark")
        await page.reload()
        await page.locator(".home .job-row").first.wait_for()
        await expect(page.locator("html")).to_have_attribute("data-theme", "dark")
        await snap("night")
        await theme("浅色", "light")
        await page.emulate_media(color_scheme="dark")
        await expect(page.locator("html")).to_have_attribute("data-theme", "light")
        await theme("跟随系统", "dark")
        await page.emulate_media(color_scheme="light")
        await expect(page.locator("html")).to_have_attribute("data-theme", "light")
        for route in ("resumes", "positions", "tasks", "settings", "components", "ai-config"):
            await page.goto(url + "/#/" + route)
            await page.locator(f'main[data-page="{route}"] h1').wait_for()
            await snap(route)
            if route == "resumes":
                await button("解析预览")
                await expect(page.locator("dialog pre")).not_to_have_text("读取中…")
                await button("关闭")
        await page.goto(url + "/#/decisions")
        await page.locator(".choice").first.wait_for()
        await snap("start")
        await page.get_by_placeholder("搜索职位、公司、城市或技能").fill("Python")
        await page.get_by_role("button", name="搜索", exact=True).click()
        await expect(page.locator(".decision-detail h2")).to_contain_text(
            "Python", ignore_case=True
        )
        await snap("search")
        await page.get_by_text("补充职位描述", exact=True).first.click()
        await page.locator("textarea").first.fill(
            "任职要求：Python、FastAPI、SQL。Docker、Kubernetes 优先。"
        )
        await snap("jd")
        await page.get_by_role("button", name="保存并重算").click()
        await expect(page.locator(".gap")).to_contain_text(
            "kubernetes", ignore_case=True
        )
        await expect(page.locator(".proof").first).to_be_visible()
        await page.evaluate("window.scrollTo(0,0)")
        await snap("board")
        await expect(page.locator(".proof")).to_have_count(1)
        await button("收藏此来源")
        await expect(page.locator(".star")).to_have_attribute("aria-pressed", "true")
        await page.get_by_label("仅收藏").check()
        await expect(page.locator(".choice")).to_have_count(1)
        await page.get_by_label("仅收藏").uncheck()
        await expect(page.locator(".choice")).to_have_count(10)
        await button("精读")
        await page.evaluate("window.scrollTo(0,0)")
        await snap("read")
        await page.get_by_label("投递版本").select_option(index=1)
        await button("加入清单")
        await button("批量对比")
        await page.locator(".comparison select").select_option("salary")
        await page.locator(".comparison select").select_option("rank")
        await expect(page.locator(".comparison tbody input").first).to_be_checked()
        await theme("深色", "dark")
        await page.evaluate("window.scrollTo(0,0)")
        await snap("compare")
        await theme("浅色", "light")
        await button("待核对 · 1")
        await expect(page.locator(".review-group")).to_have_count(1)
        await page.keyboard.press("Escape")
        await button("分栏")
        await expect(page.get_by_label("投递版本")).not_to_have_value("")
        await button("待核对 · 1")
        await button("预览这组投递清单")
        await page.get_by_text("投递清单确认", exact=True).first.wait_for()
        await expect(page.locator(".task-page")).to_contain_text("演示简历.pdf")
        await expect(page.locator(".review-target").first).to_contain_text(
            "Python", ignore_case=True
        )
        await expect(page.locator(".review-target").first).to_contain_text(
            "mock_platform"
        )
        await page.evaluate("window.scrollTo(0,0)")
        await snap("checklist")
        await page.get_by_role("button", name="确认投递", exact=True).first.click()
        await page.locator(".modal-actions .btn-primary").click()
        await expect(page.locator(".review-target")).to_have_count(0)
        await page.goto(url + "/#/records")
        await page.get_by_role("button",name="反馈与统计").click()
        await page.locator(".cohorts").first.wait_for()
        await page.locator(".cohorts select").last.select_option("platform")
        await page.evaluate("window.scrollTo(0,0)")
        await snap("outcome")
        await page.get_by_role("button",name="记录明细").click()
        await expect(page.locator("tr:has(.correct-record)").first).to_contain_text(
            "Python", ignore_case=True
        )
        await page.locator(".correct-record").first.click()
        await page.locator(".correct-choice").first.select_option("interview_invited")
        await page.get_by_role("button", name="保存更正").first.click()
        await expect(page.locator(".correct-choice")).to_have_count(0)
        await expect(page.locator("tr:has(.correct-record)").first).to_contain_text(
            "面试邀请"
        )
        await button("进度看板")
        await expect(page.locator(".kanban")).to_contain_text("面试邀请")
        await page.locator(".toast").first.wait_for(state="hidden")
        await page.evaluate("window.scrollTo(0,0)")
        await snap("kanban")
        await page.locator(".kanban button").first.click()
        await expect(page.locator(".correct-record").first).to_be_visible()
        await browser.close()
        assert not errors, errors
        print(f"Workbench passed at {w} x {h}")


def verify(folder, w, h):
    with tempfile.TemporaryDirectory() as work, socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        url = f"http://127.0.0.1:{port}"
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.upper().startswith(("RMA_", "LANGCHAIN_", "LANGSMITH_", "RESUME_"))
        }
        env.update(
            PYTHONPATH=str(Path(__file__).resolve().parents[1]),
            RMA_DEMO_MODE="auto",
            PYTHONUTF8="1",
        )
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
            ],
            cwd=work,
            env=env,
            stdout=subprocess.DEVNULL,
        )
        try:
            client = build_opener(ProxyHandler({}))
            for _ in range(100):
                try:
                    with client.open(url + "/health", timeout=1):
                        break
                except OSError:
                    if process.poll() is not None:
                        raise
                    time.sleep(0.2)
            else:
                raise TimeoutError("demo startup")
            asyncio.run(check(url, folder, w, h))
        finally:
            process.terminate()
            process.wait(timeout=20)


if __name__ == "__main__":
    folder = Path(tempfile.mkdtemp(prefix="rma-ui-"))
    print(folder, flush=True)
    verify(folder, 1360, 1050)
    verify(folder, 390, 844)
