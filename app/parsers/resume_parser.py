"""简历文本提取：ResumeParser 契约（design 8.4）与默认实现。

- PDF：基于 pypdf 提取文本层；无文本层的扫描件返回不可解析标记；
- docx：基于 python-docx 提取正文；
- doc：二进制老格式，默认实现返回不可解析（触发匹配降级，可替换实现增强）。
"""

import io
import re
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from app.infra.logging import get_logger

logger = get_logger("resume_parser")

LEGACY_VOCABULARY: set[str] = {
    "java", "python", "go", "golang", "c++", "c#", "javascript", "typescript",
    "sql", "mysql", "postgresql", "redis", "mongodb", "kafka", "rabbitmq",
    "spring", "springboot", "spring cloud", "django", "flask", "fastapi",
    "react", "vue", "angular", "node.js", "html", "css",
    "docker", "kubernetes", "k8s", "linux", "git", "jenkins", "ci/cd",
    "微服务", "分布式", "高并发", "大数据", "机器学习", "深度学习", "算法",
    "测试", "自动化测试", "性能测试", "产品经理", "运营", "销售", "市场营销",
    "财务", "会计", "人力资源", "行政", "设计", "ui", "ux",
}


SKILL_VOCABULARY = LEGACY_VOCABULARY | {
    "ai", "llm", "rag", "智能体", "提示工程", "模型微调", "向量检索", "知识库",
    "pytorch", "tensorflow", "langchain", "langgraph", "transformer", "nlp",
    "计算机视觉", "opencv", "yolo", "cuda", "数据分析", "pandas", "numpy",
    "电气", "电力系统", "电力电子", "配电", "配电柜", "高压", "低压", "继电保护",
    "电机控制", "电路", "电气设计", "电气制图", "电气原理图", "变频器", "逆变器",
    "autocad", "cad", "eplan", "pcb", "嵌入式", "单片机", "stm32", "matlab", "simulink",
    "plc", "hmi", "dcs", "scada", "自动化", "工业自动化", "上位机", "组态",
    "伺服", "运动控制", "工业机器人", "机器视觉", "梯形图", "西门子", "三菱",
    "博途", "modbus", "profinet", "ethercat", "opc ua", "pid", "传感器", "现场调试",
}
_ALIASES = {
    "golang": "go", "k8s": "kubernetes", "spring boot": "springboot",
    "人工智能": "ai", "大语言模型": "llm", "大模型": "llm", "llms": "llm",
    "检索增强生成": "rag", "agent": "智能体", "agents": "智能体",
    "自然语言处理": "nlp", "可编程逻辑控制器": "plc", "人机界面": "hmi",
    "tia portal": "博途", "siemens": "西门子", "opcua": "opc ua",
}
_WORDS = sorted(SKILL_VOCABULARY | set(_ALIASES), key=lambda k: (-len(k), k))
_LATIN = "|".join(re.escape(s) for s in _WORDS if s.isascii())
_CHINESE = "|".join(re.escape(s) for s in _WORDS if not s.isascii())
# 允许中文紧接英文技能，避免 JavaScript、Django、MySQL 误判为 Java、Go、SQL。
_SKILL_RE = re.compile(
    rf"(?<![a-z0-9_])(?:{_LATIN})(?![a-z0-9_])|{_CHINESE}", re.I | re.ASCII
)
_NEGATIVE = re.compile(r"(?:不会|不懂|不熟悉|未使用过?|没有|未掌握|无|缺乏|不要求|无需|不需要|no|without)\s*$", re.I)


_CONTACT = re.compile(r"[a-z0-9._%+-]{1,64}@[a-z0-9.-]{1,253}\.[a-z]{2,}|1[3-9]\d{9}", re.I | re.ASCII)


def without_contacts(text: str) -> str:
    """阻止邮箱名被误判为技能，用换行断开引文，避免把两段经历拼成一条。"""
    return _CONTACT.sub("\n", text)


def skill_mentions(text: str):
    """保留每次出现的位置，用于截取未经改写的原文。"""
    for match in _SKILL_RE.finditer(text):
        if _NEGATIVE.search(text[max(0, match.start() - 12):match.start()]):
            continue
        word = match.group().lower()
        yield _ALIASES.get(word, word), match.start(), match.end()


def extract_skills(text: str) -> set[str]:
    return {skill for skill, _, _ in skill_mentions(text)}


YEARS_PATTERNS = [
    re.compile(r"(\d+(?:\.\d+)?)\s*年(?:工作)?经验"),
    re.compile(r"工作经验[：:\s]*(\d+(?:\.\d+)?)\s*年"),
    re.compile(r"(\d+(?:\.\d+)?)\s*年以上"),
]


@dataclass
class ResumeRawText:
    text: str
    parseable: bool


@dataclass
class ResumeMatchProfile:
    """结构化简历画像，供匹配引擎消费。"""

    raw_text: str
    skills: set[str] = field(default_factory=set)
    years_of_experience: float | None = None

    def to_dict(self) -> dict:
        return {
            "skills": sorted(self.skills),
            "years_of_experience": self.years_of_experience,
        }


@runtime_checkable
class ResumeParser(Protocol):
    def extract_text(self, name: str, fmt: str, content: bytes) -> ResumeRawText: ...

    def is_parseable(self, name: str, fmt: str, content: bytes) -> bool: ...


class DefaultResumeParser:
    """实现 ResumeParser 契约（无需显式继承）。"""

    def extract_text(self, name: str, fmt: str, content: bytes) -> ResumeRawText:
        try:
            if fmt == "pdf":
                text = self._extract_pdf(content)
            elif fmt == "docx":
                text = self._extract_docx(content)
            else:
                return ResumeRawText(text="", parseable=False)
            return ResumeRawText(text=text, parseable=bool(text.strip()))
        except Exception as exc:  # noqa: BLE001
            logger.warning("resume_extract_failed", error=type(exc).__name__)
            return ResumeRawText(text="", parseable=False)

    def is_parseable(self, name: str, fmt: str, content: bytes) -> bool:
        return self.extract_text(name, fmt, content).parseable

    def build_profile(self, raw: ResumeRawText) -> ResumeMatchProfile:
        """从原始文本构建结构化画像：技能词命中 + 经验年限。"""
        skills = extract_skills(without_contacts(raw.text))
        years: float | None = None
        for pattern in YEARS_PATTERNS:
            m = pattern.search(raw.text)
            if m:
                years = float(m.group(1))
                break
        return ResumeMatchProfile(raw_text=raw.text, skills=skills, years_of_experience=years)

    @staticmethod
    def _extract_pdf(content: bytes) -> str:
        from pypdf import PdfReader

        doc = PdfReader(io.BytesIO(content))
        return "\n".join(page.extract_text() or "" for page in doc.pages)

    @staticmethod
    def _extract_docx(content: bytes) -> str:
        import docx

        document = docx.Document(io.BytesIO(content))
        parts = [p.text for p in document.paragraphs]
        for table in document.tables:
            for row in table.rows:
                for cell in row.cells:
                    parts.append(cell.text)
        return "\n".join(parts)