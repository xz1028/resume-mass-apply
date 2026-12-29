"""Small, local UI preferences shared across desktop launches on different ports."""

from typing import Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.ai.inputs import load_resume
from app.api.deps import get_current_user_id, get_session
from app.api.v1.errors import NotFoundError
from app.repositories.repos import PositionRepository, SettingRepository

router = APIRouter(prefix="/api/v1/workspace", tags=["workspace"])


class Appearance(BaseModel):
    theme: Literal["system", "light", "dark"]


class Bookmark(BaseModel):
    position_id: str = Field(min_length=1, max_length=2048)
    saved: bool


@router.get("")
def preferences(
    session: Session = Depends(get_session), user: str = Depends(get_current_user_id)
):
    settings = SettingRepository(session)
    return {
        "theme": settings.get(f"theme:{user}", "system"),
        "saved": settings.get(f"saved:{user}", []),
    }


@router.put("/appearance")
def appearance(
    req: Appearance,
    session: Session = Depends(get_session),
    user: str = Depends(get_current_user_id),
):
    SettingRepository(session).set(f"theme:{user}", req.theme)
    session.commit()
    return req


@router.put("/bookmark")
def bookmark(
    req: Bookmark,
    session: Session = Depends(get_session),
    user: str = Depends(get_current_user_id),
):
    settings = SettingRepository(session)
    key = f"saved:{user}"
    ids = [item for item in settings.get(key, []) if item != req.position_id]
    if req.saved:
        if not PositionRepository(session).get(req.position_id):
            raise NotFoundError("岗位已失效，请刷新")
        ids.append(req.position_id)
    settings.set(key, ids)
    session.commit()
    return {"saved": ids}


@router.get("/preview/{resume_id}")
def preview(
    resume_id: str,
    response: Response,
    session: Session = Depends(get_session),
    user: str = Depends(get_current_user_id),
):
    response.headers["Cache-Control"] = "no-store"
    result = load_resume(session, user, resume_id)
    return {"text": result.text, "error": result.error}
