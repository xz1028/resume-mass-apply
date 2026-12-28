"""AI 后台任务编排器：匹配/招呼语批任务生命周期、幂等发起、rejected 语义、增量查询。

设计（tasks 组 9）：
- asyncio.create_task + 进程内任务注册表（任务完成后释放引用）
- 任务状态落 ai_batch_tasks 表；重启后进行中任务终止（降级为规则评分语义）
- 幂等：60 秒内同版本、配置及目标岗位的未完成任务直接复用任务号
- rejected：AI 未启用/无激活配置/冷却中 → 不报错，返回 rejected 任务对象与降级消息
- 增量查询：读任务行 + 已就绪结果（毫秒级，不触发前端超时）
"""

import asyncio
import json

from sqlalchemy.orm import Session

from app.ai.cache import fingerprint, job_hash, model_hash, resume_hash_of
from app.ai.config.service import ModelConfigService
from app.ai.effective import current_scores
from app.ai.greeting.service import GREETING_PLATFORMS, GreetingService
from app.ai.inputs import ResumeInput, load_resume
from app.ai.matching.service import AiMatchingService
from app.ai.models import AiBatchTaskRow, AiMatchScopeRow
from app.ai.repositories import (
    AiBatchTaskRepository,
    AiMatchCacheRepository,
    ModelConfigRepository,
)
from app.api.v1.errors import GreetingEditConflictError, NotFoundError
from app.config import DEFAULT_USER_ID, settings
from app.domain.models import JobPosition, TaskStatus
from app.infra.logging import get_logger

logger = get_logger("ai_tasks")

_running_tasks: dict[str, asyncio.Task] = {}


def _start(task_id: str, work) -> None:
    background = asyncio.create_task(work)
    _running_tasks[task_id] = background
    background.add_done_callback(lambda _: _running_tasks.pop(task_id, None))


async def rerank(session: Session, user_id: str, pairs: list[tuple[JobPosition, str]]) -> list[dict]:
    """按给定顺序精排。一个版本只解析一次，缺失或失败时保留该项的规则分。"""
    service = AiMatchingService(session)
    resumes: dict[str, ResumeInput] = {}
    results = []
    for position, resume_id in pairs:
        if resume_id not in resumes:
            resumes[resume_id] = load_resume(session, user_id, resume_id or "")
        resume = resumes[resume_id]
        if resume.error:
            results.append(
                {"status": "fallback", "ai_score": None, "reason": "", "degrade_message": resume.error}
            )
            continue
        result = await service.score_one(user_id, resume.text, position, resume_id=resume_id)
        results.append(
            {k: result[k] for k in ("status", "ai_score", "reason", "degrade_message", "run_id")}
        )
    AiMatchCacheRepository(session).lru_cleanup()
    session.commit()
    return results


def _recommendation_positions(session: Session, top_n: int) -> list:
    """推荐展示范围职位集合（与 GET /recommendations 同 top_n 口径，D1：只读不改）。"""
    from app.config import settings as app_settings
    from app.infra.crypto import get_crypto
    from app.services.matching_service import MatchingService
    from app.services.resume_service import ResumeService

    resume_service = ResumeService(session, get_crypto(), app_settings.resume_storage_dir)
    items = MatchingService(session, resume_service).get_recommendations(DEFAULT_USER_ID, top_n)[
        "items"
    ]
    return [item["position"] for item in items]


class AiTaskOrchestrator:
    def __init__(self, session: Session) -> None:
        self._session = session

    # ---------- 匹配批任务发起 ----------

    async def create_matching_task(self, top_n: int = 50) -> dict:
        """幂等发起：rejected 场景不报错返回降级消息；否则返回 202 任务号。"""
        repo = AiBatchTaskRepository(self._session)
        availability = ModelConfigService(self._session).availability()
        if availability["state"] != "ready":
            return self._reject_match(top_n, availability["message"])
        resume = load_resume(self._session, DEFAULT_USER_ID)
        if resume.error:
            return self._reject_match(top_n, resume.error)

        positions = _recommendation_positions(self._session, top_n)
        active = ModelConfigRepository(self._session).get_active()
        if active is None:
            return self._reject_match(top_n, "未配置模型服务，使用规则评分")
        model = model_hash(self._session, active)
        request_hash = fingerprint(
            resume_hash_of(resume.text, resume.resume_id),
            [job_hash(position, model) for position in positions],
        )
        existing = repo.find_recent_running("match", DEFAULT_USER_ID, top_n)
        if existing is not None:
            scope = self._session.get(AiMatchScopeRow, existing.task_id)
            if scope and scope.request_hash == request_hash:
                return self._task_view(existing)

        row = repo.create(kind="match", user_id=DEFAULT_USER_ID, top_n=top_n, total=len(positions))
        self._session.add(AiMatchScopeRow(task_id=row.task_id, request_hash=request_hash))
        repo.set_status(row.task_id, "running")
        self._session.commit()
        task_id = row.task_id

        _start(task_id, self._run_matching(task_id, resume, positions))
        return self._task_view(repo.get(task_id))

    def _reject_match(self, top_n: int, message: str) -> dict:
        repo = AiBatchTaskRepository(self._session)
        row = repo.create(kind="match", user_id=DEFAULT_USER_ID, top_n=top_n)
        repo.set_status(row.task_id, "rejected", message)
        repo.lru_cleanup()
        self._session.commit()
        return self._task_view(row)

    async def _run_matching(
        self, task_id: str, resume: ResumeInput, positions: list[JobPosition]
    ) -> None:
        """只处理用户发起时确定的版本和岗位，避免切换默认简历后意外发出其他材料。"""
        session = _new_session()
        try:
            repo = AiBatchTaskRepository(session)
            scope = session.get(AiMatchScopeRow, task_id)
            if scope is None:
                return
            result_ids = []
            service = AiMatchingService(session)
            done = 0
            fallback = 0

            def on_progress(position_id: str, result: dict) -> None:
                nonlocal done, fallback
                done += 1
                if result.get("status") != "ok":
                    fallback += 1
                elif result.get("cache_id") is not None:
                    result_ids.append(result["cache_id"])
                    scope.result_ids_json = json.dumps(result_ids)
                try:
                    repo.update_progress(task_id, done, fallback)
                    if fallback == 1 and result.get("degrade_message"):
                        repo.set_status(task_id, "running", result["degrade_message"])
                    session.commit()
                except Exception:  # noqa: BLE001
                    session.rollback()

            await service.score_batch(
                DEFAULT_USER_ID, resume.text, positions, on_progress, resume_id=resume.resume_id
            )
            repo.update_progress(task_id, done, fallback, status="completed")
            session.commit()
            cache_repo = AiMatchCacheRepository(session)
            cache_repo.lru_cleanup()
            repo.lru_cleanup()
            session.commit()
            logger.info("ai_matching_task_completed", task_id=task_id, done=done, fallback=fallback)
        except Exception:  # noqa: BLE001
            logger.exception("ai_matching_task_failed", task_id=task_id)
            _safe_set_status(task_id, "rejected", "任务执行异常，已回退规则评分")
        finally:
            session.close()

    # ---------- 匹配任务查询（增量） ----------

    def matching_task_result(self, task_id: str) -> dict:
        """增量查询：任务行 + 已就绪职位评分（毫秒级）。任务不存在沿用 40401。"""
        row = self._session.get(AiBatchTaskRow, task_id, populate_existing=True)
        if row is None:
            raise NotFoundError(f"AI 任务不存在: {task_id}")
        view = self._task_view(row)

        if row.kind != "match":
            return view

        items: list[dict] = []
        if row.status in ("running", "completed"):
            scope = self._session.get(AiMatchScopeRow, task_id, populate_existing=True)
            ready_ids = set(json.loads(scope.result_ids_json)) if scope else set()
            if ready_ids:
                try:
                    positions = _recommendation_positions(self._session, row.top_n)
                except (NotFoundError, OSError):
                    positions = []
                scores = current_scores(self._session, row.user_id, positions)
                for position in positions:
                    key = position.key
                    cached = scores.get(key)
                    if cached is not None and cached.revision in ready_ids:
                        items.append(
                            {
                                "position_id": key,
                                "ai_score": cached.score,
                                "reason": cached.reason,
                                "status": "ok",
                            }
                        )
        view["items"] = items
        view["ai_state_summary"] = _state_summary(row)
        if len(items) < row.done - row.fallback_count:
            view["ai_state_summary"] = "partial" if items else "all_fallback"
            view["degrade_message"] = "部分评分已过期或输入已变更，请重新发起匹配"
        return view

    # ---------- 招呼语批任务 ----------

    async def prepare_greetings(self, delivery_task_id: str) -> dict:
        """prepare：缓存命中立即就绪；未命中入后台生成；AI 不可用全部 template。"""
        from app.repositories.repos import TaskRepository

        task_repo = TaskRepository(self._session)
        task = task_repo.get(delivery_task_id)
        if task is None:
            raise NotFoundError(f"投递任务不存在: {delivery_task_id}")
        if task.status != TaskStatus.pending_confirm:
            raise GreetingEditConflictError("任务已确认或已终态，不能继续生成招呼语")

        repo = AiBatchTaskRepository(self._session)
        greet_positions = [
            p
            for p in _positions_by_ids(self._session, task.target_position_ids)
            if p.platform_id in GREETING_PLATFORMS
        ]
        row = repo.create(
            kind="greeting",
            user_id=DEFAULT_USER_ID,
            top_n=len(task.target_position_ids),
            delivery_task_id=delivery_task_id,
            total=len(greet_positions),
        )
        repo.set_status(row.task_id, "running")
        self._session.commit()
        task_id = row.task_id

        _start(task_id, self._run_greetings(task_id, delivery_task_id))
        return self._task_view(repo.get(task_id))

    async def _run_greetings(self, task_id: str, delivery_task_id: str) -> None:
        session = _new_session()
        try:
            repo = AiBatchTaskRepository(session)
            row = repo.get(task_id)
            if row is None:
                return
            task_row = _get_delivery_task(session, delivery_task_id)
            if task_row is None or task_row.status != TaskStatus.pending_confirm:
                repo.set_status(task_id, "rejected", "投递任务不存在或已确认")
                session.commit()
                return
            positions = [
                p
                for p in _positions_by_ids(session, task_row.target_position_ids)
                if p.platform_id in GREETING_PLATFORMS
            ]
            resume = load_resume(session, task_row.user_id, task_row.resume_id)
            if resume.error:
                repo.set_status(task_id, "rejected", resume.error + "，已回退固定模板")
                session.commit()
                return

            service = GreetingService(session)
            progress = {"done": 0, "fallback": 0}
            semaphore = asyncio.Semaphore(settings.ai_concurrency)

            async def _one(position) -> None:
                async with semaphore:
                    try:
                        result = await service.generate_one(
                            task_row.user_id,
                            resume.text,
                            position,
                            delivery_task_id,
                            resume_id=resume.resume_id,
                        )
                    except Exception as exc:
                        session.rollback()
                        logger.warning(
                            "greeting_failed", position_id=position.key, error_type=type(exc).__name__
                        )
                        result = {"status": "template"}
                    progress["done"] += 1
                    if result.get("status") != "ok":
                        progress["fallback"] += 1
                    repo.update_progress(task_id, progress["done"], progress["fallback"])
                    session.commit()

            await asyncio.gather(*[_one(p) for p in positions])
            repo.update_progress(task_id, progress["done"], progress["fallback"], status="completed")
            session.commit()
            repo.lru_cleanup()
            session.commit()
            logger.info("greeting_task_completed", task_id=task_id, done=progress["done"])
        except Exception:  # noqa: BLE001
            logger.exception("greeting_task_failed", task_id=task_id)
            _safe_set_status(task_id, "rejected", "招呼语生成异常，已回退固定模板")
        finally:
            session.close()

    # ---------- 视图 ----------

    @staticmethod
    def _task_view(row: AiBatchTaskRow) -> dict:
        return {
            "task_id": row.task_id,
            "kind": row.kind,
            "status": row.status,
            "total": row.total,
            "done": row.done,
            "fallback_count": row.fallback_count,
            "degrade_message": row.degrade_message or "",
            "delivery_task_id": row.delivery_task_id or "",
        }


def _state_summary(row: AiBatchTaskRow) -> str:
    if row.status == "rejected":
        return "off"
    if row.done == 0:
        return "off"
    if row.fallback_count == 0:
        return "all_ai"
    if row.fallback_count >= row.done:
        return "all_fallback"
    return "partial"


def _positions_by_ids(session: Session, position_ids: list) -> list:
    from app.repositories.repos import PositionRepository

    return PositionRepository(session).get_by_ids(position_ids)


def _get_delivery_task(session: Session, delivery_task_id: str):
    from app.repositories.repos import TaskRepository

    return TaskRepository(session).get(delivery_task_id)


def _new_session():
    from app.infra.database import get_database

    return get_database().session()


def _safe_set_status(task_id: str, status: str, message: str) -> None:
    session = _new_session()
    try:
        AiBatchTaskRepository(session).set_status(task_id, status, message)
        session.commit()
    except Exception:  # noqa: BLE001
        session.rollback()
    finally:
        session.close()
