from typing import Literal

from fastapi import APIRouter, Request, HTTPException
from pydantic import BaseModel

from app.components.manager import ComponentError, manager
from app.components.runtime import probe

router = APIRouter(prefix="/api/v1/components", tags=["components"])


class Operation(BaseModel):
    action: Literal["install", "enable", "disable", "remove", "test"]


@router.get("")
def inventory():
    return {"items": manager.items()}


@router.post("/{name}")
def manage(name: Literal["browser", "onnx"], operation: Operation, request: Request):
    # Reject form posts and cross-origin calls. No user-provided URLs, paths or commands.
    origin = request.headers.get("origin")
    if (
        request.url.hostname not in ("localhost", "127.0.0.1", "::1")
        or request.client is None
        or request.client.host not in ("127.0.0.1", "::1")
        or (origin and origin != f"{request.url.scheme}://{request.url.netloc}")
        or request.headers.get("content-type", "").split(";")[0] != "application/json"
    ):
        raise HTTPException(403, "组件管理仅接受本机同源请求")
    try:
        if operation.action == "test":
            return {"message": probe(name)}
        manager.change(name, operation.action)
        return inventory()
    except ComponentError as exc:
        raise HTTPException(409, str(exc)) from None
    except Exception:
        raise HTTPException(409, "操作失败，请检查组件及本机环境") from None
