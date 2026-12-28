"""浏览器组件状态查询 API（tasks 2.6，design 决策 D5）。

核心绿色包不含 playwright；启用真实平台前前端查询本接口，
组件缺失以 available=false 正常返回（非错误响应）+ 获取指引文案。
探测无导入副作用（try/except import）。
"""

from fastapi import APIRouter

router = APIRouter(prefix="/api/v1/platform-access", tags=["browser-component"])

GUIDE_TEXT = (
    "绿色包不含 Playwright。如需启用真实平台，请按开发者指南在 Python 源码环境运行。"
    "模拟招聘平台的演示不受影响。"
)


@router.get("/browser-component")
def browser_component_status() -> dict:
    try:
        import playwright.sync_api  # noqa: F401

        available = True
        reason = ""
    except ImportError:
        available = False
        reason = "未安装 playwright 组件"
    return {
        "available": available,
        "reason": reason,
        "guide": "" if available else GUIDE_TEXT,
    }