"""Legacy platform guard, backed by the component manager."""
from fastapi import APIRouter

from app.components.manager import manager

router = APIRouter(prefix="/api/v1/platform-access", tags=["browser-component"])


@router.get("/browser-component")
def browser_component_status() -> dict:
    available = manager.state("browser") in ("ready", "source")
    return {
        "available": available,
        "reason": "" if available else "浏览器驱动未就绪",
        "guide": "" if available else "请前往组件管理，安装或启用浏览器驱动并运行自检。",
    }
