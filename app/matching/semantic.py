"""岗位方向召回。默认使用离线稀疏向量，可指定本机 SentenceTransformer 目录。"""

import math
import os
import re
from functools import lru_cache
from pathlib import Path

from app.parsers.resume_parser import extract_skills

# 相近概念只参与召回，不能作为技能证据。
_CONCEPTS = (
    {"rag", "向量检索", "知识库", "langchain"},
    {"智能体", "langchain", "langgraph", "提示工程", "llm"},
    {"llm", "模型微调", "nlp", "transformer", "rag"},
    {"ai", "机器学习", "深度学习", "pytorch", "tensorflow", "llm", "智能体"},
    {"机器视觉", "计算机视觉", "opencv", "yolo"},
    {"电气设计", "电气制图", "电气原理图", "配电柜", "eplan", "autocad", "电气"},
    {"配电", "配电柜", "电力系统", "继电保护", "高压", "低压"},
    {"电力电子", "电机控制", "变频器", "逆变器"},
    {"plc", "梯形图", "博途", "工业自动化", "自动化", "西门子", "三菱"},
    {"运动控制", "伺服", "工业机器人", "电机控制", "ethercat"},
    {"组态", "hmi", "scada", "dcs", "上位机"},
    {"modbus", "profinet", "opc ua", "ethercat"},
    {"sql", "mysql", "postgresql"},
    {"java", "spring", "springboot", "spring cloud"},
    {"python", "django", "flask", "fastapi"},
)
_TOKENS = re.compile(r"[a-z][a-z0-9_+#.]*|[\u4e00-\u9fff]+", re.I | re.ASCII)


def _vector(text: str) -> dict[str, float]:
    skills = extract_skills(text)
    weights = {f"s:{skill}": 3 for skill in skills}
    weights.update({f"c:{i}": 2 for i, group in enumerate(_CONCEPTS) if skills & group})
    for word in _TOKENS.findall(text.lower()):
        if word.isascii():
            weights[word] = 1
        else:
            for i in range(len(word) - 1):
                weights[word[i:i+2]] = 0.25
    return weights


@lru_cache(maxsize=1)
def _local_model(path: str):
    if not Path(path).is_dir():
        raise ValueError("本地模型目录不可用")
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(path, local_files_only=True, trust_remote_code=False)


def similarities(resume: str, jobs: list[str]) -> tuple[str, list[float]]:
    if not jobs:
        return "concepts", []
    from app.components.runtime import manager, onnx_scores

    state = manager.state("onnx")
    if state == "ready":
        try:
            return "onnx", onnx_scores(resume, jobs)
        except Exception:
            state = "failed"
    path = os.getenv("RESUME_EMBEDDING_PATH")
    if path:
        try:
            model = _local_model(path)
            query, *rows = model.encode(
                [resume, *jobs], normalize_embeddings=True, show_progress_bar=False
            )
            scores = [sum(float(a) * float(b) for a, b in zip(query, row, strict=True))
                      for row in rows]
            if len(scores) == len(jobs) and all(math.isfinite(x) for x in scores):
                return "sentence-transformers", [min(1., max(0., x)) for x in scores]
        except Exception:
            # 可选依赖缺失、目录损坏等情况在返回值显式标记，避免记录原文或绝对路径。
            pass
    source = _vector(resume)
    scores = []
    for job in jobs:
        target = _vector(job)
        # 单向归一化，不因简历额外技能而降低重叠度。
        common = sum(weight for key, weight in target.items() if key in source)
        scores.append(common / (sum(target.values()) or 1))
    return ("concepts-fallback" if path or state in ("failed","repair") else "concepts"), scores
