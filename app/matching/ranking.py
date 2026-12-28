"""按岗位要求评分，原文证据和方向相似度分别计算。"""

import re

from app.config import settings
from app.domain.models import JobIntention, JobPosition
from app.matching.engine import parse_experience_requirement
from app.matching.semantic import similarities
from app.parsers.resume_parser import ResumeMatchProfile, skill_mentions, without_contacts

_PREFERRED = re.compile(r"加分|优先|更佳|最好|优选|preferred|plus|nice to have", re.I)
_UNCERTAIN = re.compile(r"待确认|待定|待核实|另议|面议|可能需要|不确定")
_REQUIRED = re.compile(r"必须|必备|必需|要求|条件|mandatory|required|must", re.I)
_SECTION = re.compile(
    r"^(?:任职要求|岗位要求|岗位职责|工作内容|任职资格|必备(?:技能|条件)?|"
    r"加分(?:项|条件)?|优先(?:考虑|条件)?|待确认(?:项)?|requirements?|preferred|nice to have)"
    r"(?=\s*[:：]|$)", re.I,
)


def _requirements(position: JobPosition) -> tuple[list[str], list[str], list[str]]:
    jd = (position.jd_text or "").strip()
    required, preferred, unknown = [], [], []
    if not jd:
        unknown.append("缺少 JD，暂按标题估算")
    section = required
    for line in re.split(r"[\n。；;]", jd or position.title):
        line = line.strip()
        header = _SECTION.match(line)
        if header:
            heading = header.group()
            section = (preferred if _PREFERRED.search(heading) else
                       unknown if _UNCERTAIN.search(heading) else required)
            line = line[header.end():].lstrip(" ：:")
        for clause in re.split(r"[，,]|(?=加分项|待确认|必备[:：])", line):
            if not clause.strip():
                continue
            target = section
            if _UNCERTAIN.search(clause):
                target = unknown
            elif _PREFERRED.search(clause):
                target = preferred
            elif _REQUIRED.search(clause):
                target = required
            skills = [word for word, _, _ in skill_mentions(clause)]
            if len(skills) > 1 and re.search(r"或|任选|至少一|\bor\b", clause, re.I):
                unknown.append(clause.strip()[:80])
                continue
            target.extend(skills)
            if (not skills and (target is unknown or _REQUIRED.search(clause))
                    or re.search(r"学历|本科|硕士|博士|资格证|证书|英语", clause)):
                unknown.append(clause.strip()[:80])
    if not required and not preferred:
        unknown.append("未识别可核对的技能要求")
    return (list(dict.fromkeys(required)),
            [s for s in dict.fromkeys(preferred) if s not in required],
            list(dict.fromkeys(unknown)))


def _quotes(text: str) -> dict[str, str]:
    quotes = {}
    for fragment in re.split(r"[。！？；;\r\n]", text):
        for skill, start, end in skill_mentions(fragment):
            # 即使原文为超长单行，也保证引文包含技能词。
            quotes.setdefault(skill, fragment[max(0, start-40):end+40].strip())
    return quotes


def _cities(value: str) -> set[str]:
    return {part.strip().split("·")[0].removesuffix("市")
            for part in re.split(r"[/、,，]", value or "") if part.strip()}


def _experience(job: JobPosition) -> str:
    if job.experience_req and job.experience_req != "未知":
        return job.experience_req
    # 仅采纳明确的年限条件，不将公司或产品年龄、加分条件视为限制。
    for clause in re.split(r"[。，；\n;,]", job.jd_text or ""):
        if (re.search(r"年(?:以上|以下)?(?:相关|工作|开发)*经验", clause)
                and not _PREFERRED.search(clause) and not _UNCERTAIN.search(clause)
                and parse_experience_requirement(clause) != (None, None)):
            return clause.strip()[:80]
    return ""


def _conditions(profile: ResumeMatchProfile, job: JobPosition, intent: JobIntention,
                unknown: list[str], conflicts: list[str]) -> dict[str, bool | None]:
    checks = {}
    expected = _cities(intent.city or "")
    if expected and not expected.intersection({"不限", "全国"}):
        cities = _cities(job.city)
        if cities & expected:
            checks["city"] = True
        elif not cities or cities.intersection({"不限", "全国", "远程", "未知", "待定"}):
            checks["city"] = None
            unknown.append("工作城市待确认")
        else:
            checks["city"] = False
            conflicts.append(f"城市不符（{job.city}）")
    if intent.salary_min is not None or intent.salary_max is not None:
        floor, ceiling = intent.salary_min or 0, intent.salary_max or float("inf")
        low, high = job.salary_min, job.salary_max
        if (high is not None and high < floor) or (low is not None and low > ceiling):
            checks["salary"] = False
            conflicts.append("月薪与期望区间不重叠")
        elif ((low is not None and high is not None)
              or any(v is not None and floor <= v <= ceiling for v in (low, high))):
            checks["salary"] = True
        else:
            checks["salary"] = None
            unknown.append("月薪待确认")
    experience = _experience(job)
    lower, upper = parse_experience_requirement(experience)
    years = profile.years_of_experience
    if lower is not None or upper is not None:
        if years is None:
            checks["experience"] = None
            unknown.append("简历经验年限待确认")
        else:
            checks["experience"] = ((lower is None or years >= lower)
                                    and (upper is None or years <= upper))
            if not checks["experience"]:
                conflicts.append(f"经验年限不符（{experience}）")
    elif "不限" not in experience:
        checks["experience"] = None
        unknown.append("经验要求待确认")
    return checks


def rank_many(profile: ResumeMatchProfile, positions: list[JobPosition], intention: JobIntention,
              *, weights: dict[str, float] | None = None) -> list[dict]:
    """按输入顺序返回，简历证据提取一次，向量按批次计算。"""
    weights = weights or {
        "skill": settings.weight_skill, "experience": settings.weight_experience,
        "city": settings.weight_city, "salary": settings.weight_salary,
    }
    text = without_contacts(profile.raw_text)
    quotes = _quotes(text)
    backend, scores = similarities(
        text, [p.title + "\n" + (p.jd_text or "") for p in positions]
    )
    output = []
    for job, semantic in zip(positions, scores, strict=True):
        required, preferred, unknown = _requirements(job)
        requested = {**dict.fromkeys(required, 2), **dict.fromkeys(preferred, 1)}
        evidence = {s: quotes[s] for s in requested if s in quotes}
        gaps = [s for s in requested if s not in evidence]
        skill = (sum(requested[s] for s in evidence) / sum(requested.values())
                 if requested else None)

        conflicts = []
        checks = _conditions(profile, job, intention, unknown, conflicts)
        has_jd = bool((job.jd_text or "").strip())
        known = int(has_jd) + len(requested) + sum(v is not None for v in checks.values())
        coverage = known / (known + len(unknown))
        # 不把未知条件当成命中。已识别技能中，召回相似度最多贡献技能分的 20%。
        factors = {k: v for k, v in checks.items() if v is not None}
        factors["skill"] = 0.8 * (skill or 0.) + 0.2 * semantic
        raw = sum(weights[k] * v for k, v in factors.items()) / (sum(weights[k] for k in factors) or 1)
        score = max(0, min(100, round(100 * raw)))
        insufficient = not (has_jd and requested)
        if insufficient:
            score = 5 * round(score * 0.11)
        if conflicts:
            score = round(score * 0.29)
        output.append({
            "score": score, "required": required, "preferred": preferred,
            "evidence": evidence, "gaps": gaps, "unknown": unknown,
            "semantic": round(semantic, 4), "semantic_backend": backend,
            "constraints": conflicts, "coverage": round(coverage, 4),
            "skill_coverage": round(skill, 4) if skill is not None else None,
            "insufficient": insufficient,
            "suggestions": [f"可突出 {s} 相关经历，原文「{quote}」" for s, quote in evidence.items()],
        })
    return output


def rank(profile: ResumeMatchProfile, position: JobPosition, intention: JobIntention,
         *, weights: dict[str, float] | None = None) -> dict:
    return rank_many(profile, [position], intention, weights=weights)[0]
