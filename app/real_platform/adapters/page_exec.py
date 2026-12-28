"""页面对接执行器：命令 → Playwright 页面操作（三平台共用骨架，差异由 pages 配置隔离）。

执行链路含：验证码特征检测（转人工门闸）、风控信号检测、登录态恢复、
结果解析、幂等复核。页面结构变更时仅改 pages 配置与本模块映射。
"""

from datetime import datetime
from urllib.parse import urlsplit

from app.real_platform.adapters.evidence import (
    detail_link,
    detail_url as _detail_url,
    external_id,
    match_status as _match_status,
    salary_evidence,
)
from app.infra.logging import get_logger
from app.platforms.spi import (
    ApplyResult,
    PlatformAuthExpiredError,
    PlatformRateLimitedError,
    PlatformUnavailableError,
    StatusReceipt,
)
from app.real_platform.browser import risk as risk_detector
from app.real_platform.browser.selectors import SelectorGroup, try_locate

logger = get_logger("page_exec")

PUBLISH_DAYS_DEFAULT = 30


def execute(adapter, page, command):
    """命令路由：fetch/submit/status/validate/auth_flow/fetch_jd。"""
    op = command.op_type.value
    if op == "fetch":
        return _execute_fetch(adapter, page, command)
    if op == "submit":
        return _execute_submit(adapter, page, command)
    if op == "status":
        return _execute_status(adapter, page, command)
    if op == "validate":
        return _execute_validate(adapter, page, command)
    if op == "auth_flow":
        return _execute_auth_flow(adapter, page, command)
    if op == "fetch_jd":
        return _execute_fetch_jd(adapter, page, command)
    raise PlatformUnavailableError(f"未知命令类型: {op}")


# ---------- 通用工具 ----------

def _first(page, group: SelectorGroup, adapter=None):
    """多候选选择器依次尝试，返回首个命中元素或 None（失败记录 parse_stage）。"""

    def attempt(selector: str):
        try:
            locator = page.locator(selector)
            if locator.count() > 0:
                return locator.first
            return None
        except Exception:  # noqa: BLE001
            return None

    report = try_locate(group, attempt)
    if not report.ok and group.parse_stage and adapter is not None:
        # 关键定位组失败 → 页面结构变更特征
        risk_detector.raise_for_parse_failure(adapter.platform_id, adapter._session_factory(), report.parse_stage)
    return None if not report.ok else page.locator(group.candidates[report.success_index]).first


def _text(el) -> str:
    try:
        return (el.inner_text() or "").strip()
    except Exception:  # noqa: BLE001
        return ""


def _check_page_signals(adapter, page) -> None:
    """页面级信号：验证码特征 → 门闸；风控文案 → 异常归类；登录页重定向 → 授权过期。"""
    pages = adapter.pages
    url = page.url.lower()
    if any(hint in url for hint in pages.CAPTCHA_URL_HINTS):
        from app.real_platform.browser import captcha as captcha_gate

        captcha_gate.open_challenge(adapter._session_factory(), adapter.platform_id, "navigation")
        raise PlatformRateLimitedError(f"平台 {adapter.platform_id} 需人机验证，已转人工处理")
    body = ""
    try:
        body = page.locator("body").inner_text()[:2000]
    except Exception:  # noqa: BLE001
        pass
    login_hint = any(mark in url for mark in pages.LOGIN_URL_MARKS)
    risk_detector.raise_for_page_text(body, adapter.platform_id, adapter._session_factory(), login_url_hint=login_hint)


def _ensure_login(adapter, page) -> None:
    """登录态检查：登录态特征元素缺失 → 授权过期。"""
    group = SelectorGroup(
        name="login_state",
        candidates=adapter.pages.LOGIN_STATE_SELECTORS,
        parse_stage="login_state_missing",
    )

    def attempt(selector: str):
        try:
            locator = page.locator(selector)
            return locator if locator.count() > 0 else None
        except Exception:  # noqa: BLE001
            return None

    report = try_locate(group, attempt)
    if not report.ok:
        raise PlatformAuthExpiredError(
            f"平台 {adapter.platform_id} 登录态已失效，请重新授权"
        )


# ---------- 拉取 ----------

def _card_value(card, selectors, attribute=None) -> str:
    for selector in selectors:
        matches = card.locator(selector)
        if matches.count() == 0:
            continue
        el = matches.first
        value = el.get_attribute(attribute) if attribute else _text(el)
        if value:
            return value.strip()
    return ""


def _card_signals(card, pages, salary_text):
    low, high, signals = salary_evidence(salary_text)
    tags = {
        _text(tag)
        for selector in pages.CARD_TAG_SELECTORS
        for tag in card.locator(selector).all()
    }

    def tagged(yes, no):
        if bool(tags & yes) == bool(tags & no):
            return None
        return bool(tags & yes)

    signals.update(
        source=pages.PLATFORM_ID,
        recruiter_activity=_card_value(card, pages.CARD_ACTIVITY_SELECTORS),
        published_at=_card_value(card, pages.CARD_PUBLISH_SELECTORS),
        is_headhunter=tagged({"猎头", "猎头职位", "猎头招聘"}, {"非猎头", "企业直招"}),
        is_outsourcing=tagged({"外包", "外包职位", "项目外包"}, {"非外包"}),
    )
    return low, high, signals


def _execute_fetch(adapter, page, command):
    pages = adapter.pages
    page.goto(command.payload["search_url"], timeout=45000)
    page.wait_for_load_state("networkidle", timeout=30000)
    _check_page_signals(adapter, page)
    _ensure_login(adapter, page)
    container = _first(
        page, SelectorGroup("result_container", pages.RESULT_CONTAINER_SELECTORS,
                            parse_stage="result_container"), adapter
    )
    if container is None:
        return []

    cards = []
    for selector in pages.CARD_SELECTORS:
        found = container.locator(selector)
        if found.count() > 0:
            cards = found.all()
            break
    positions: list[dict] = []
    expire = adapter.derive_expire(PUBLISH_DAYS_DEFAULT)
    for card in cards[:50]:
        try:
            href = _card_value(card, pages.CARD_LINK_SELECTORS, "href")
            position_id, url = detail_link(pages, href)
            salary = _card_value(card, pages.CARD_SALARY_SELECTORS)
            low, high, signals = _card_signals(card, pages, salary)
            positions.append({
                "position_id": position_id,
                "platform_id": adapter.platform_id,
                "title": _card_value(card, pages.CARD_TITLE_SELECTORS),
                "company": _card_value(card, pages.CARD_COMPANY_SELECTORS),
                "city": _card_value(card, pages.CARD_CITY_SELECTORS).split("·")[0].strip(),
                "salary_min": low,
                "salary_max": high,
                "industry": _card_value(card, pages.CARD_INDUSTRY_SELECTORS),
                "experience_req": _card_value(card, pages.CARD_EXPERIENCE_SELECTORS),
                "publish_expire_at": expire,
                "detail_url": url,
                "signals": signals,
            })
        except Exception:  # 单张卡片缺失或格式变动不影响其他职位
            logger.debug("card_parse_skip", platform_id=adapter.platform_id)
    return positions


def _parse_salary(text: str) -> tuple[int | None, int | None]:
    return salary_evidence(text)[:2]


# ---------- 投递 ----------

def _open_detail(adapter, page, position):
    url = _detail_url(adapter, position)
    page.goto(url, timeout=45000)
    page.wait_for_load_state("networkidle", timeout=30000)
    _check_page_signals(adapter, page)
    _ensure_login(adapter, page)
    _require_target(adapter, page, position)


def _require_target(adapter, page, position):
    current_id, _ = detail_link(adapter.pages, page.url)
    if current_id != external_id(position.position_id):
        raise PlatformUnavailableError("跳转后的职位与目标编号不符，已停止操作")


def _unique(scope, selectors, *, visible=True):
    """动作与回执必须唯一。不能用第一张相邻卡片或不可见模板兜底。"""
    for selector in selectors:
        elements = scope.locator(selector)
        count = elements.count()
        if count > 1:
            return None
        if count == 1 and (not visible or elements.first.is_visible()):
            return elements.first
    return None


def _outcome(pages, position, outcome: str, reason=None) -> ApplyResult:
    return ApplyResult(
        success=outcome in {"contacted", "messaged", "delivered"},
        platform_record_ref=pages.receipt_ref(position.position_id),
        receipt_time=datetime.now(),
        outcome=outcome,
        failure_reason=reason,
    )


def _uncertain(pages, position):
    return _outcome(pages, position, "unverified", "缺少该职位的明确回执，请在平台核实后再操作")


def _belongs_to(node, job_id):
    # 详情页上的独立区域可能携带另一条记录的标记，冲突时不使用。
    return node is not None and all(
        node.get_attribute(attr) in (None, job_id)
        for attr in ("data-job-id", "data-position-id")
    )


def _detail_area(page, pages, position):
    job_id = external_id(position.position_id)
    area = _unique(page, [
        f"[data-job-id='{job_id}']",
        f"[data-position-id='{job_id}']",
        *pages.DETAIL_ACTION_SELECTORS,
    ])
    return area if _belongs_to(area, job_id) else None


def _existing_result(adapter, page, position):
    pages = adapter.pages
    _require_target(adapter, page, position)
    area = _detail_area(page, pages, position)
    if not area:
        return None
    boss = pages.PLATFORM_ID == "boss_zhipin"
    buttons = pages.CHAT_BUTTON_SELECTORS if boss else pages.APPLY_BUTTON_SELECTORS
    for selector in [*pages.ALREADY_APPLIED_SELECTORS, *buttons, ".apply-status"]:
        signal = _unique(area, [selector])
        if _belongs_to(signal, external_id(position.position_id)) and _text(signal) in pages.ALREADY_APPLIED_TEXTS:
            return _outcome(pages, position, "contacted" if boss else "delivered")
    return None


def _execute_submit(adapter, page, command):
    pages = adapter.pages
    position = command.payload["position"]
    _open_detail(adapter, page, position)
    existing = _existing_result(adapter, page, position)
    if existing:
        return existing
    area = _detail_area(page, pages, position)
    if not area:
        return ApplyResult(False, failure_reason="未定位到目标职位操作区域")
    if any(mark in _text(area) for mark in ("职位已关闭", "已停止招聘", "职位已下线", "该职位已失效")):
        return ApplyResult(False, failure_reason="职位已关闭")

    timeout = getattr(command, "timed_out", None)
    if timeout and timeout.is_set():
        return _uncertain(pages, position)
    # 从首次点击起任何超时都可能是请求已被受理，禁止再走投递重试链路。
    try:
        if pages.PLATFORM_ID == "boss_zhipin":
            return _apply_boss_chat(adapter, page, position, command.payload.get("greeting"), timeout)
        if pages.PLATFORM_ID == "zhilian":
            return _apply_zhilian(adapter, page, position, command.payload["resume_file"], timeout)
        if pages.PLATFORM_ID == "job51":
            return _apply_job51(adapter, page, position, timeout)
        return ApplyResult(False, failure_reason="未知投递平台")
    except Exception as exc:
        logger.warning("submit_needs_review", platform_id=pages.PLATFORM_ID, error=type(exc).__name__)
        return _uncertain(pages, position)


def _after_click(adapter, page, position, timeout):
    page.wait_for_timeout(1500)
    _check_page_signals(adapter, page)
    if timeout and timeout.is_set():
        raise TimeoutError
    _require_target(adapter, page, position)


def _sent_count(chat, pages, greeting):
    return sum(
        message.is_visible() and _text(message) == greeting
        for message in chat.locator(", ".join(pages.SENT_MESSAGE_SELECTORS)).all()
    )


def _apply_boss_chat(adapter, page, position, greeting: str | None, timeout=None):
    pages = adapter.pages
    area = _detail_area(page, pages, position)
    chat_btn = _unique(area, pages.CHAT_BUTTON_SELECTORS) if area else None
    job_id = external_id(position.position_id)
    if not _belongs_to(chat_btn, job_id) or not chat_btn.is_enabled():
        return ApplyResult(False, failure_reason="未定位到可用的沟通按钮")
    chat_btn.click()
    _after_click(adapter, page, position, timeout)
    # 仅在目标详情页内的聊天框操作。跳到无法确认归属的会话时留待人工核实。
    chat = _unique(page, pages.CHAT_PANEL_SELECTORS)
    if not _belongs_to(chat, job_id):
        return _existing_result(adapter, page, position) or _uncertain(pages, position)
    greeting = greeting or f"您好，我对贵公司「{position.title}」职位很感兴趣，期待进一步沟通！"
    box = _unique(chat, pages.GREETING_SEND_SELECTORS)
    send = _unique(chat, pages.GREETING_SEND_BUTTON_SELECTORS)
    if not _belongs_to(box, job_id) or not _belongs_to(send, job_id):
        return _existing_result(adapter, page, position) or _uncertain(pages, position)
    if _belongs_to(chat, job_id) and _sent_count(chat, pages, greeting):
        return _outcome(pages, position, "messaged")
    box.fill(greeting)
    if not _belongs_to(chat, job_id) or not send.is_enabled() or (timeout and timeout.is_set()):
        return _uncertain(pages, position)
    _require_target(adapter, page, position)
    send.click()
    _after_click(adapter, page, position, timeout)
    if _belongs_to(chat, job_id) and _sent_count(chat, pages, greeting):
        return _outcome(pages, position, "messaged")
    return _uncertain(pages, position)


def _apply_zhilian(adapter, page, position, resume_file, timeout=None):
    return _apply_form(adapter, page, position, resume_file, timeout)


def _apply_job51(adapter, page, position, timeout=None):
    return _apply_form(adapter, page, position, None, timeout)


def _apply_form(adapter, page, position, resume_file, timeout):
    pages = adapter.pages
    area = _detail_area(page, pages, position)
    apply_btn = _unique(area, pages.APPLY_BUTTON_SELECTORS) if area else None
    job_id = external_id(position.position_id)
    if not _belongs_to(apply_btn, job_id) or not apply_btn.is_enabled():
        return ApplyResult(False, failure_reason="未定位到可用的申请按钮")
    apply_btn.click()
    _after_click(adapter, page, position, timeout)
    existing = _existing_result(adapter, page, position)
    if existing:
        return existing
    dialog = _unique(page, pages.APPLY_CONFIRM_DIALOG_SELECTORS)
    if not _belongs_to(dialog, job_id):
        return _uncertain(pages, position)
    if pages.PLATFORM_ID == "zhilian":
        upload = _unique(dialog, pages.RESUME_UPLOAD_SELECTORS, visible=False)
        mime = {
            "pdf": "application/pdf",
            "doc": "application/msword",
            "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        }
        if (not _belongs_to(upload, job_id) or not resume_file or not resume_file.content
                or resume_file.format not in mime or (timeout and timeout.is_set())):
            return _uncertain(pages, position)
        _require_target(adapter, page, position)
        upload.set_input_files({
            "name": f"resume.{resume_file.format}", "mimeType": mime[resume_file.format],
            "buffer": resume_file.content,
        })
        _after_click(adapter, page, position, timeout)
    confirm = _unique(dialog, pages.APPLY_CONFIRM_BUTTON_SELECTORS)
    if (not _belongs_to(dialog, job_id) or not _belongs_to(confirm, job_id)
            or not confirm.is_enabled() or (timeout and timeout.is_set())):
        return _uncertain(pages, position)
    _require_target(adapter, page, position)
    confirm.click()
    _after_click(adapter, page, position, timeout)
    return _existing_result(adapter, page, position) or _uncertain(pages, position)


# ---------- 状态查询 ----------

def _execute_status(adapter, page, command):
    pages = adapter.pages
    status_map = command.payload["status_map"]
    page.goto(command.payload["status_url"], timeout=45000)
    page.wait_for_load_state("networkidle", timeout=30000)
    _check_page_signals(adapter, page)
    _ensure_login(adapter, page)
    expected = urlsplit(command.payload["status_url"])
    current = urlsplit(page.url)
    if (current.scheme, current.netloc, current.path) != (expected.scheme, expected.netloc, expected.path):
        return []
    # 结构化列表按属性和状态标签配对。纯文本只认同一行的完整编号和唯一状态。
    rows = page.locator("[data-job-id], [data-position-id]").all()
    lines = []
    for row in rows:
        if not row.is_visible():
            continue
        job_id = row.get_attribute("data-job-id") or row.get_attribute("data-position-id")
        status = _unique(row, pages.STATUS_SELECTORS)
        if not job_id or not _belongs_to(row, job_id) or not _belongs_to(status, job_id):
            continue
        if _text(status) in status_map:
            lines.append(f"{job_id} {_text(status)}")
    body = "\n".join(lines) if rows else _text(page.locator("body"))
    receipts = []
    now = datetime.now()
    for ref in command.payload["record_refs"]:
        key = ref.platform_record_ref
        if not key or not key.startswith(pages.receipt_ref("")):
            continue
        raw_id = external_id(key.split(":", 1)[1])
        new_status = _match_status(body, raw_id, status_map)
        if new_status is not None:
            receipts.append(StatusReceipt(
                record_ref=key,
                new_status=new_status,
                receipt_time=now,
                receipt_seq=len(receipts) + 1,
            ))
    return receipts


# ---------- 授权校验 ----------

def _execute_validate(adapter, page, command):
    pages = adapter.pages
    page.goto(command.payload["probe_url"], timeout=45000)
    page.wait_for_load_state("networkidle", timeout=30000)
    _check_page_signals(adapter, page)

    group = SelectorGroup("login_state", pages.LOGIN_STATE_SELECTORS)
    report = try_locate(
        group,
        lambda sel: page.locator(sel) if page.locator(sel).count() > 0 else None,
    )
    return "authorized" if report.ok else "unauthorized"


# ---------- 授权会话 ----------

def _execute_auth_flow(adapter, page, command):
    pages = adapter.pages
    session = command.payload.get("auth_session")
    page.goto(pages.LOGIN_URL, timeout=45000)
    page.wait_for_timeout(1000)

    # 等待用户在浏览器窗口完成登录（仅依赖登录态特征元素，不读表单）
    deadline = command.deadline_deadline() or 300
    import time as _time

    start = _time.monotonic()
    while _time.monotonic() - start < min(deadline, 480):
        if session and session.status == "cancelled":
            return None
        try:
            if page.locator(pages.LOGIN_STATE_SELECTORS[0]).count() > 0:
                break
            url = page.url.lower()
            if any(hint in url for hint in pages.CAPTCHA_URL_HINTS):
                if session:
                    session.mark("captcha_pending")
                page.wait_for_timeout(3000)
                continue
        except Exception:  # noqa: BLE001
            pass
        page.wait_for_timeout(LOGIN_POLL_INTERVAL * 1000)
    else:
        raise PlatformAuthExpiredError("登录等待超时，请重新发起授权")

    if session:
        session.mark("waiting_login") if session.status == "browser_opening" else None
    state = page.context.storage_state()
    from app.real_platform.browser.state_store import storage_state_to_credential

    return storage_state_to_credential(state)


LOGIN_POLL_INTERVAL = 2

# ---------- JD 文本抓取（AI 匹配消费） ----------

def _execute_fetch_jd(adapter, page, command):
    """访问职位详情页提取职位描述正文；失败抛平台异常（由 fetcher 走降级拼接）。"""
    pages = adapter.pages
    position = command.payload.get("position")
    if position is None:
        raise PlatformUnavailableError("fetch_jd 命令缺少职位参数")
    _open_detail(adapter, page, position)

    container = _first(
        page,
        SelectorGroup("detail_container", pages.DETAIL_CONTAINER_SELECTORS, parse_stage="detail_container"),
        adapter,
    )
    if container is None:
        raise PlatformUnavailableError("职位详情容器定位失败，页面结构可能已变更")
    try:
        jd_text = (container.inner_text() or "").strip()
    except Exception as exc:  # noqa: BLE001
        raise PlatformUnavailableError(f"职位描述提取失败: {exc}") from exc
    if not jd_text:
        raise PlatformUnavailableError("职位描述为空，页面结构可能已变更")
    return jd_text
