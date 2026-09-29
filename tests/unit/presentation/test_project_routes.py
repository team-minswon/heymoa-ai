"""프로젝트 분석 접수의 실패 응답입니다. 라우트는 잡지 않고 매핑표가 계약의 코드로 옮깁니다."""

from typing import Any

import httpx
import pytest

from heymoa.application.dto.project_analysis.run import ProjectRunConflictError
from tests.doubles.app import app_with
from tests.unit.presentation import test_project_analysis as wire

payload = wire.payload
URL = "/internal/v1/project-analyses"


class _Failing:
    def __init__(self, error: Exception) -> None:
        self.error = error

    async def accept(self, request: Any) -> Any:
        raise self.error


async def _post(error: Exception, body: dict[str, Any]) -> httpx.Response:
    app = app_with(project_analysis=_Failing(error), origins=("https://server.test",))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        return await client.post(URL, json=body)


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (ProjectRunConflictError("다른 입력"), (409, "PROJECT_ANALYSIS_CONFLICT")),
        (OSError("private-db-url"), (503, "PROJECT_ANALYSIS_UNAVAILABLE")),
        (ValueError("무결성"), (503, "PROJECT_ANALYSIS_UNAVAILABLE")),
    ],
    ids=["conflict", "storage", "restore"],
)
async def test_접수_실패는_계약의_상태와_코드입니다(
    payload: dict[str, Any], error: Exception, expected: tuple[int, str]
) -> None:
    response = await _post(error, payload)

    assert (response.status_code, response.json()["code"]) == expected


async def test_접수_실패_응답에_원래_메시지가_없습니다(payload: dict[str, Any]) -> None:
    response = await _post(OSError("private-db-url"), payload)

    assert "private-db-url" not in response.text
