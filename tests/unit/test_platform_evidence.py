"""无浏览器、无网络的职位采集与提交回执样例。"""

from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from app.domain.models import DeliveryStatus, JobIntention
from app.platforms.spi import EncryptedResumeRef, PlatformRecordRef, PlatformUnavailableError, PositionDTO
from app.real_platform.adapters import page_exec as ops
from app.real_platform.adapters.base import RealPlatformAdapterBase
from app.real_platform.adapters.evidence import salary_evidence
from app.real_platform.browser.worker import BrowserCommand, CommandTimeoutError, OpType, PlatformBrowserWorker
from app.real_platform.pages import boss, job51, zhilian


class Node:
    """显式控制各区域的文本、可见性和点击结果。"""

    def __init__(self, text="", **attrs):
        self.text = text
        self.attrs = attrs
        self.children = {}
        self.click = Mock()
        self.fill = Mock()
        self.set_input_files = Mock()
        self.is_visible = Mock(return_value=True)
        self.is_enabled = Mock(return_value=True)
        self.get_attribute = attrs.get

    def add(self, selector, *nodes):
        self.children[selector] = list(nodes)
        return nodes[0]

    def locator(self, selector):
        nodes = self.children.get(selector, [])
        first = nodes[0] if nodes else None
        return NS(count=lambda: len(nodes), all=lambda: nodes, first=first,
                  inner_text=lambda: first.inner_text() if first else "")

    def inner_text(self):
        return self.text


class OfflinePage(Node):
    def __init__(self, pages):
        super().__init__()
        self.visits = []
        self.add("body", Node())
        self.add(pages.LOGIN_STATE_SELECTORS[0], Node())
        self.area = self.add(pages.DETAIL_ACTION_SELECTORS[0], Node())
        self.wait_for_timeout = Mock()
        self.wait_for_load_state = Mock()

    def goto(self, url, **kwargs):
        self.url = url
        self.visits.append(url)


def scenario(pages, position=None):
    adapter = RealPlatformAdapterBase(pages, 20)
    position = position or PositionDTO("A123", pages.PLATFORM_ID, "Python", "示例", "深圳")
    command = BrowserCommand(OpType.SUBMIT, {
        "position": position,
        "resume_file": EncryptedResumeRef("示例", "docx", b"sample"),
    })
    return adapter, OfflinePage(pages), command


@pytest.mark.parametrize("pages,href,url", [
    (boss, "/job_detail/A123.html?track=1", "https://www.zhipin.com/job_detail/A123.html"),
    (job51, "//jobs.51job.com/shenzhen/A123.html#frag", "https://jobs.51job.com/shenzhen/A123.html"),
    (zhilian, "/jobdetail/A123.htm", "https://www.zhaopin.com/jobdetail/A123.htm"),
])
def test_card_jd_and_existing_receipt_use_same_link(pages, href, url):
    adapter, page, command = scenario(pages)
    group = page.add(pages.RESULT_CONTAINER_SELECTORS[-1], Node())
    card = group.add(pages.CARD_SELECTORS[-1], Node())
    card.add(pages.CARD_TITLE_SELECTORS[-1], Node("Python", href=href))
    card.add(pages.CARD_LINK_SELECTORS[-1], Node("Python", href=href))
    card.add(pages.CARD_COMPANY_SELECTORS[0], Node("示例公司"))
    card.add(pages.CARD_CITY_SELECTORS[0], Node("深圳·南山"))
    card.add(pages.CARD_SALARY_SELECTORS[-1], Node("15–25K·13薪"))
    card.add(pages.CARD_ACTIVITY_SELECTORS[0], Node("刚刚活跃"))
    card.add(pages.CARD_EXPERIENCE_SELECTORS[0], Node("1-3年"))
    card.add(pages.CARD_TAG_SELECTORS[0], Node("猎头"), Node("非外包"))
    card.add(pages.CARD_PUBLISH_SELECTORS[0], Node("今天"))
    fetch = BrowserCommand(OpType.FETCH, {
        "intent": JobIntention(industry="意向行业"), "search_url": "https://example.invalid/"
    })
    [position] = adapter._validate_positions(ops.execute(adapter, page, fetch))
    assert position.position_id == "A123"
    assert position.detail_url == url
    assert position.industry == ""
    assert position.experience_req == "1-3年"
    assert (position.salary_min, position.salary_max) == (15000, 25000)
    assert position.signals == {
        "source": pages.PLATFORM_ID, "recruiter_activity": "刚刚活跃", "published_at": "今天",
        "is_headhunter": True, "is_outsourcing": False, "salary_raw": "15–25K·13薪",
        "salary_months": 13, "salary_period": "month", "salary_unit": "K", "salary_currency": "CNY",
    }
    page.add(pages.DETAIL_CONTAINER_SELECTORS[0], Node("需要 Python 与 SQL"))
    assert ops.execute(adapter, page, BrowserCommand(OpType.FETCH_JD, {"position": position})) == "需要 Python 与 SQL"
    existing = page.area.add(pages.ALREADY_APPLIED_SELECTORS[0], Node(pages.ALREADY_APPLIED_TEXTS[0]))
    command.payload["position"] = position
    result = ops.execute(adapter, page, command)
    assert page.visits[-2:] == [url, url]
    assert result.success and result.outcome == ("contacted" if pages == boss else "delivered")
    existing.click.assert_not_called()


@pytest.mark.parametrize("url", [
    "https://www.zhipin.com.invalid/job_detail/A123.html",
    "https://www.zhipin.com@invalid.example/job_detail/A123.html",
    "https://www.zhipin.com/job_detail/B456.html",
    "javascript:void(0)",
    "/web/geek/chat?job=A123",
    "http://www.zhipin.com/job_detail/A123.html",
])
def test_invalid_or_mismatched_detail_rejected_before_navigation(url):
    adapter, page, command = scenario(boss)
    command.payload["position"].detail_url = url
    with pytest.raises(PlatformUnavailableError):
        ops.execute(adapter, page, command)
    assert page.visits == []


def test_redirect_never_submits_to_another_job():
    adapter, page, command = scenario(boss)
    chat = page.area.add(boss.CHAT_BUTTON_SELECTORS[0], Node())
    page.goto = lambda *args, **kwargs: setattr(page, "url", boss.DETAIL_URL_PATTERN + "other.html")
    with pytest.raises(PlatformUnavailableError):
        ops.execute(adapter, page, command)
    chat.click.assert_not_called()


@pytest.mark.parametrize("raw,monthly,period", [
    ("1.5-2万元/月", (15000, 20000), "month"),
    ("8千–1.2万/月", (8000, 12000), "month"),
    ("12K-18K", (12000, 18000), "month"),
    ("24-36万/年", (20000, 30000), "year"),
    ("年薪24万", (20000, None), "year"),
    ("300-500元/天", (None, None), "day"),
    ("50元/小时", (None, None), "hour"),
    ("面议", (None, None), None),
    ("15-30", (None, None), None),
    ("$10-30K/月", (None, None), None),
    ("1-2万", (None, None), None),
])
def test_salary_evidence(raw, monthly, period):
    low, high, signals = salary_evidence(raw)
    assert (low, high) == monthly
    assert signals["salary_raw"] == raw
    assert signals["salary_period"] == period


@pytest.mark.parametrize("case", ["no_box", "no_send", "wrong_chat", "no_receipt", "timeout", "verified"])
def test_boss_requires_sent_message_in_target_chat(case):
    adapter, page, command = scenario(boss)
    page.add("body", Node("其他职位 已沟通"))
    page.area.add(boss.CHAT_BUTTON_SELECTORS[0], Node("立即沟通"))
    chat_id = "B456" if case == "wrong_chat" else "A123"
    chat = page.add(boss.CHAT_PANEL_SELECTORS[0], Node(**{"data-job-id": chat_id}))
    box, send = Node(), Node()
    if case != "no_box":
        chat.add(boss.GREETING_SEND_SELECTORS[0], box)
    if case != "no_send":
        chat.add(boss.GREETING_SEND_BUTTON_SELECTORS[0], send)
    if case == "verified":
        send.click.side_effect = lambda: chat.add(", ".join(boss.SENT_MESSAGE_SELECTORS), Node(box.fill.call_args.args[0]))
    if case == "timeout":
        send.click.side_effect = TimeoutError()
    result = ops.execute(adapter, page, command)
    assert result.success == (case == "verified")
    assert result.outcome == ("messaged" if case == "verified" else "unverified")
    if case in {"no_box", "no_send", "wrong_chat"}:
        send.click.assert_not_called()
    else:
        send.click.assert_called_once()
        assert "附上" not in box.fill.call_args.args[0]


@pytest.mark.parametrize("pages", [zhilian, job51])
@pytest.mark.parametrize("case", ["no_dialog", "no_receipt", "verified", "timeout"])
def test_application_requires_job_receipt_after_confirmation(pages, case):
    adapter, page, command = scenario(pages)
    page.add("body", Node("其他职位 已投递"))
    page.area.add(pages.APPLY_BUTTON_SELECTORS[0], Node("申请职位"))
    dialog = Node()
    if case != "no_dialog":
        page.add(pages.APPLY_CONFIRM_DIALOG_SELECTORS[0], dialog)
    if pages == zhilian:
        upload = dialog.add(pages.RESUME_UPLOAD_SELECTORS[0], Node())
    confirm = dialog.add(pages.APPLY_CONFIRM_BUTTON_SELECTORS[0], Node())
    if case == "verified":
        confirm.click.side_effect = lambda: page.area.add(".apply-status", Node("申请成功"))
    if case == "timeout":
        confirm.click.side_effect = TimeoutError()
    result = ops.execute(adapter, page, command)
    assert result.success == (case == "verified")
    assert result.outcome == ("delivered" if case == "verified" else "unverified")
    if case != "no_dialog":
        confirm.click.assert_called_once()
        if pages == zhilian:
            assert "wordprocessingml" in upload.set_input_files.call_args.args[0]["mimeType"]


@pytest.mark.parametrize("structured", [True, False])
def test_only_status_for_matching_job_and_platform_is_used(structured):
    adapter, page, _ = scenario(boss)
    page.add("body", Node("岗位 A123 面试邀请\n岗位 B456 不合适\n岗位 B4560 已读"))
    if structured:
        a, b = Node(**{"data-job-id": "A123"}), Node(**{"data-position-id": "B456"})
        a.add(".status", Node("面试邀请"))
        b.add(".status", Node("不合适"))
        page.add("[data-job-id], [data-position-id]", a, b)
    refs = ["boss:A123", "boss:B456", "boss:B45", "boss:C", "job51:A123"]
    command = BrowserCommand(OpType.STATUS, {
        "record_refs": [PlatformRecordRef(str(i), ref) for i, ref in enumerate(refs)],
        "status_url": boss.MY_MESSAGE_URL, "status_map": boss.STATUS_LABEL_MAP,
    })
    receipts = ops.execute(adapter, page, command)
    assert [(r.record_ref, r.new_status) for r in receipts] == [
        ("boss:A123", DeliveryStatus.interview_invited),
        ("boss:B456", DeliveryStatus.rejected),
    ]
    assert ops._match_status("A123 已读\nA123 面试邀请", "A123", boss.STATUS_LABEL_MAP) is None
    assert ops._match_status("A123 B456 面试邀请", "A123", boss.STATUS_LABEL_MAP) is None


def test_worker_timeout_never_reissues_command(test_env, monkeypatch):
    from app.real_platform.adapters.boss_zhipin import BossZhipinAdapter

    adapter = BossZhipinAdapter()
    worker = PlatformBrowserWorker(adapter.platform_id)
    monkeypatch.setattr(adapter._session_manager, "worker_for", lambda _: worker)
    monkeypatch.setattr(worker, "start", Mock())
    monkeypatch.setattr(worker, "submit", Mock(side_effect=CommandTimeoutError()))
    position = PositionDTO("A123", boss.PLATFORM_ID, "Python", "示例", "深圳")
    result = adapter.submit_application(position, None, None)
    assert not result.success and result.outcome == "unverified"
    assert result.platform_record_ref == "boss:A123"
    worker.submit.assert_called_once()


def test_mismatched_application_dialog_cannot_receive_resume():
    adapter, page, command = scenario(zhilian)
    page.area.add(zhilian.APPLY_BUTTON_SELECTORS[0], Node("申请职位"))
    dialog = page.add(zhilian.APPLY_CONFIRM_DIALOG_SELECTORS[0], Node(**{"data-position-id": "B456"}))
    upload = dialog.add(zhilian.RESUME_UPLOAD_SELECTORS[0], Node())
    result = ops.execute(adapter, page, command)
    assert not result.success and result.outcome == "unverified"
    upload.set_input_files.assert_not_called()


def test_changed_conversation_cannot_confirm_another_jobs_message():
    adapter, page, command = scenario(boss)
    page.area.add(boss.CHAT_BUTTON_SELECTORS[0], Node("立即沟通"))
    chat = page.add(boss.CHAT_PANEL_SELECTORS[0], Node(**{"data-job-id": "A123"}))
    box = chat.add(boss.GREETING_SEND_SELECTORS[0], Node())
    send = chat.add(boss.GREETING_SEND_BUTTON_SELECTORS[0], Node())

    def switch_conversation():
        chat.attrs["data-job-id"] = "B456"
        chat.add(", ".join(boss.SENT_MESSAGE_SELECTORS), Node(box.fill.call_args.args[0]))

    send.click.side_effect = switch_conversation
    result = ops.execute(adapter, page, command)
    assert not result.success and result.outcome == "unverified"
    send.click.assert_called_once()


def test_worker_skips_timed_out_queued_application(monkeypatch):
    worker = PlatformBrowserWorker(boss.PLATFORM_ID)
    command = BrowserCommand(OpType.SUBMIT)
    command.timed_out.set()
    monkeypatch.setattr(worker, "_ensure_session", Mock())
    worker._execute(command)
    worker._ensure_session.assert_not_called()
