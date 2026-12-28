"""平台返回的职位链接、薪资和状态。这里只做离线校验，不请求网络。"""

import re
from decimal import Decimal
from unicodedata import normalize
from urllib.parse import urljoin, urlsplit

from app.domain.models import DeliveryStatus
from app.platforms.spi import PlatformUnavailableError


def external_id(raw_id: str) -> str:
    """兼容旧记录中误存的详情页后缀。"""
    return re.sub(r"\.html?$", "", raw_id, flags=re.I)


def detail_link(pages, href: str) -> tuple[str, str]:
    """仅允许平台详情地址。保留来源路径，丢弃跟踪参数和片段。"""
    if not href or "\\" in href or any(c.isspace() for c in href):
        raise PlatformUnavailableError("无效职位链接")
    try:
        url = urlsplit(urljoin(pages.DETAIL_URL_PATTERN, href))
    except ValueError as exc:
        raise PlatformUnavailableError("无效职位链接") from exc
    match = re.fullmatch(pages.DETAIL_PATH, url.path)
    if url.scheme != "https" or url.netloc.lower() not in pages.DETAIL_HOSTS or not match:
        raise PlatformUnavailableError("非本平台的职位详情地址")
    return match[1], f"https://{url.netloc.lower()}{url.path}"


def detail_url(adapter, position) -> str:
    pages = adapter.pages
    if getattr(position, "platform_id", pages.PLATFORM_ID) != pages.PLATFORM_ID:
        raise PlatformUnavailableError("职位平台与当前账号不符")
    job_id = external_id(position.position_id)
    href = getattr(position, "detail_url", "") or pages.DETAIL_URL_PATTERN + job_id + pages.DETAIL_SUFFIX
    parsed_id, url = detail_link(pages, href)
    if parsed_id != job_id:
        raise PlatformUnavailableError("职位链接与目标编号不符")
    return url


_PERIODS = {"月": "month", "年": "year", "日": "day", "天": "day", "周": "week", "时": "hour", "小时": "hour"}
_UNITS = {"K": 1000, "千": 1000, "万": 10000, "元": 1}
_SALARY = re.compile(
    r"(?:(月|年|日|周|时)薪[:：]?)?(?:人民币|CNY|¥)?"
    r"(\d{1,8}(?:\.\d+)?)(万|千|K|元)?"
    r"(?:[-–—~至](\d{1,8}(?:\.\d+)?)(万|千|K|元)?)?"
    r"元?(?:/(月|年|日|天|周|小时|时))?(?:[·•*×xX](\d{1,2})薪)?"
)


def salary_evidence(text: str) -> tuple[int | None, int | None, dict]:
    """仅统一人民币月薪或明确年薪的月均额。日、时薪无工时依据时不折算。"""
    signals = dict(salary_raw=text or "", salary_currency=None, salary_period=None,
                   salary_unit=None, salary_months=None)
    value = re.sub(r"\s+", "", normalize("NFKC", text or "")).upper()
    match = _SALARY.fullmatch(value)
    if not match:
        return None, None, signals
    prefix, low, unit1, high, unit2, suffix, months = match.groups()
    unit = unit2 or unit1
    if prefix and suffix and _PERIODS[prefix] != _PERIODS[suffix]:
        return None, None, signals
    period = _PERIODS.get(prefix or suffix)
    # 国内招聘卡片的 K 和“×薪”是月薪简写，无周期的裸金额不猜。
    if not period and (unit == "K" or months):
        period = "month"
    signals.update(salary_currency="CNY" if unit else None, salary_period=period,
                   salary_unit=unit, salary_months=int(months) if months else None)
    if not unit or period not in {"month", "year"} or (high and not unit2):
        return None, None, signals
    divisor = 12 if period == "year" else 1
    minimum = int(Decimal(low) * _UNITS[unit1 or unit] / divisor)
    maximum = int(Decimal(high) * _UNITS[unit] / divisor) if high else None
    if minimum <= 0 or (maximum is not None and maximum < minimum):
        return None, None, signals
    return minimum, maximum, signals


def match_status(body_text: str, raw_id: str, status_map: dict) -> DeliveryStatus | None:
    """仅接受单条完整的编号与状态对，正文缺编号或有冲突时保留原状态。"""
    if not raw_id:
        return None
    labels = "|".join(map(re.escape, status_map))
    row = re.compile(
        rf"(?:(?:岗位|职位)(?:编号|ID)?|(?:编号|ID)(?=[：:\s]))?[：:\s]*{re.escape(raw_id)}"
        rf"(?:\.html?)?[：:\s|]+(?:状态[：:\s]*)?({labels})"
    )
    statuses = {
        status_map[m[1]]
        for line in body_text.splitlines()
        if (m := row.fullmatch(line.strip()))
    }
    return next(iter(statuses)) if len(statuses) == 1 else None
