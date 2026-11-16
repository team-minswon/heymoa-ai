"""라우터는 실패 응답을 손으로 만들지 않습니다. 코드 · 상태는 `exception_handlers.py` 의 표가 정합니다."""

import ast
from pathlib import Path

ROUTERS = Path(__file__).resolve().parents[3] / "src/heymoa/presentation/api"


def _raises_http_exception(path: Path) -> bool:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return any(
        isinstance(node, ast.Name | ast.Attribute)
        and (getattr(node, "id", None) or getattr(node, "attr", None)) == "HTTPException"
        for node in ast.walk(tree)
    )


def test_라우터는_HTTPException을_직접_만들지_않습니다() -> None:
    """손으로 만든 실패는 계약의 `{code, message}` 모양과 SSE 코드 표를 비켜 갑니다."""
    offenders = [
        path.relative_to(ROUTERS).as_posix()
        for path in sorted(ROUTERS.rglob("*.py"))
        if _raises_http_exception(path)
    ]

    assert offenders == []
