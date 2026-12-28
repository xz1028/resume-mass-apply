"""AI 入口只接受可解析的简历正文，禁止把原始文件或错误详情传给模型。"""

from dataclasses import dataclass

from cryptography.exceptions import InvalidTag
from sqlalchemy.orm import Session

from app.api.v1.errors import NotFoundError
from app.config import settings
from app.infra.crypto import get_crypto
from app.parsers.resume_parser import DefaultResumeParser
from app.repositories.repos import ResumeRepository
from app.services.resume_service import ResumeService


@dataclass(frozen=True)
class ResumeInput:
    resume_id: str
    text: str = ""
    error: str = ""


def load_resume(session: Session, user_id: str, resume_id: str | None = None) -> ResumeInput:
    """只有省略版本时才查默认简历。指定版本缺失时禁止换用其他简历。"""
    if resume_id is None:
        default = ResumeRepository(session).get_default(user_id)
        if default is None:
            return ResumeInput("", error="未找到默认简历，请先上传并设为默认")
        resume_id = default.resume_id
    try:
        profile, content = ResumeService(
            session, get_crypto(), settings.resume_storage_dir
        ).get_decrypted(user_id, resume_id)
    except (NotFoundError, OSError, InvalidTag):
        return ResumeInput(resume_id, error="所选简历已删除或无法读取，请重新选择文件")
    raw = DefaultResumeParser().extract_text(profile.name, profile.format.value, content)
    if not raw.parseable or not raw.text.strip():
        return ResumeInput(resume_id, error="无法提取简历正文，请更换为有文字层的 PDF 或 DOCX")
    return ResumeInput(resume_id, text=raw.text)
