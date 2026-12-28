"""模型输出缓存的统一指纹。读取只使用本地数据，不抓取页面或请求模型。"""

import hashlib
import json

from sqlalchemy.orm import Session

from app.ai.ai_settings import AiSettings
from app.ai.jd.fetcher import local_jd
from app.ai.models import AiModelConfigRow
from app.ai.prompts import build_greeting_messages, build_match_messages
from app.config import settings
from app.domain.models import JobPosition


def fingerprint(*values) -> str:
    data = json.dumps(values, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(data.encode()).hexdigest()


def resume_hash_of(resume_text: str, resume_id: str = "") -> str:
    return fingerprint(resume_id, resume_text)


def jd_hash_of(jd_text: str) -> str:
    return fingerprint(jd_text)


def model_hash(session: Session, active: AiModelConfigRow, *, greeting: bool = False) -> str:
    """包括提示模板、模型配置和出站策略。密钥不解密，不存储模板及输入明文。"""
    options = AiSettings(session).get_all()
    tone = options.pop("ai_greeting_tone")
    limit = options.pop("ai_greeting_max_len")
    template = (
        build_greeting_messages("", "", tone, limit) if greeting else build_match_messages("", "")
    )
    return fingerprint(
        active.config_id,
        active.provider,
        active.base_url,
        active.model_name,
        hashlib.sha256(active.api_key_cipher or b"").hexdigest(),
        options,
        settings.ai_input_insufficient_threshold_chars,
        template,
    )


def job_hash(position: JobPosition, model: str, jd: str | None = None) -> str:
    return fingerprint(
        model,
        position.key,
        position.title,
        position.company,
        position.city,
        position.detail_url,
        position.salary_min,
        position.salary_max,
        position.experience_req,
        position.industry,
        jd_hash_of(local_jd(position) if jd is None else jd),
    )
