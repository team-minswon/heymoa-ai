"""외부 provider 를 부르는 공통 HTTP 함수를 담습니다."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx

type Json = dict[str, "Json"] | list["Json"] | str | int | float | bool | None
"""JSON 본문입니다."""

__all__ = [
    "EXPIRED",
    "MALFORMED",
    "FailureError",
    "Json",
    "Transport",
    "as_dict",
    "bearer",
    "request",
    "rows",
]

MALFORMED = "외부 도구가 예상과 다른 응답을 줬습니다."
"""성공 응답의 모양이 예상과 다를 때의 사용자 문구입니다."""

EXPIRED = "연동이 만료됐습니다. 워크스페이스 설정에서 다시 연결해 주세요."
"""401·403 응답의 사용자 문구입니다."""


class FailureError(Exception):
    """사용자에게 보여줄 실패입니다. 바깥 서비스가 준 오류 본문은 `detail` 에 둡니다."""

    def __init__(self, message: str, *, detail: str = "") -> None:
        super().__init__(message)
        self.detail = detail


@dataclass(frozen=True, slots=True)
class Transport:
    """provider 하나의 외부 호출 클라이언트를 만듭니다."""

    timeout_seconds: float
    """외부 호출 한 번의 시간 상한(초)입니다."""

    transport: Any = None
    """httpx transport 입니다. 테스트가 바꿔 끼웁니다."""

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=self.timeout_seconds, transport=self.transport)


def bearer(token: str) -> str:
    """토큰 앞에 `Bearer` 를 붙입니다."""
    return f"Bearer {token}" if token else ""


async def request(
    transport: Transport,
    method: str,
    url: str,
    *,
    headers: dict[str, str],
    json: dict[str, Any] | None = None,
    params: dict[str, str] | None = None,
    describe: Callable[[int, Json], FailureError | None] | None = None,
) -> Json:
    """HTTP 요청을 한 번 보내고 성공 본문을 돌려줍니다.

    Args:
        describe: provider 의 오류 본문을 `FailureError` 로 옮깁니다. 없으면 상태 코드만 싣습니다.

    Raises:
        FailureError: 응답이 실패이거나 호출이 실패했을 때입니다.
    """
    try:
        async with transport.client() as client:
            response = await client.request(method, url, headers=headers, json=json, params=params)
        if response.status_code in (401, 403):
            raise FailureError(EXPIRED)
        if response.status_code >= 400:
            failure = describe(response.status_code, _lenient(response)) if describe else None
            raise failure or FailureError(f"외부 도구가 {response.status_code}를 돌려줬습니다.")
        parsed: Json = response.json()
        return parsed
    except FailureError:
        raise
    except Exception as exc:
        raise FailureError(f"외부 도구 호출에 실패했습니다: {type(exc).__name__}") from exc


def _lenient(response: httpx.Response) -> Json:
    """오류 응답 본문을 읽습니다. JSON 이 아니면 None 입니다."""
    try:
        parsed: Json = response.json()
        return parsed
    except Exception:
        return None


def rows(body: Any) -> list[dict[str, Any]]:
    """본문을 딕셔너리 목록으로 확인합니다.

    Raises:
        FailureError: 목록이 아니거나 딕셔너리가 아닌 항목이 하나라도 있을 때입니다.
    """
    if not isinstance(body, list) or any(not isinstance(item, dict) for item in body):
        raise FailureError(MALFORMED)
    return body


def as_dict(body: Any) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise FailureError(MALFORMED)
    return body
