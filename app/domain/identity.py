"""Public job keys are stable across refreshes and scoped to one platform."""

from urllib.parse import quote, unquote


def position_key(platform_id: str, position_id: str) -> str:
    if platform_id == "mock_platform" and not position_id.startswith("~"):
        return position_id
    return "~" + quote(platform_id, safe="") + ":" + quote(position_id, safe="")


def position_pair(key: str) -> tuple[str, str]:
    if key.startswith("~") and ":" in key:
        platform, identifier = key[1:].split(":", 1)
        return unquote(platform), unquote(identifier)
    return "mock_platform", key
