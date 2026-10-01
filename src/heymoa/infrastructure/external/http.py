"""외부 provider를 부르는 공통 경로.

이 계층은 **langchain도 LangGraph도 모릅니다.** 토큰을 문자열로 받고 응답을 `dict`로
돌려줍니다. 도구 선언과 렌더는 `tools/`가 갖습니다. 갈라 두면 provider 호출을
httpx transport 하나만 세워서 테스트할 수 있습니다.

실패는 `FailureError`로 올립니다. 사용자에게 보여줄 문구를 이미 들고 있고,
`tools/`의 경계가 그것을 `ToolResult`로 바꿉니다.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx

type Json = dict[str, "Json"] | list["Json"] | str | int | float | bool | None
"""JSON 본문입니다. provider마다 모양이 달라서 이 이상 못 좁힙니다."""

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
"""모양이 틀린 성공 응답을 빈 결과로 바꾸면 안 됩니다. 프록시가 200과 함께 오류
본문을 주는 경우가 있고, 그것을 빈 목록으로 받으면 장애가 "없습니다"로 보입니다."""

EXPIRED = "연동이 만료됐습니다. 워크스페이스 설정에서 다시 연결해 주세요."
"""401·403의 사용자 문구입니다. 어느 provider든 유저가 할 일이 같아서 하나입니다."""


class FailureError(Exception):
    """사용자에게 보여줄 실패입니다. 이 계층 밖으로 나가지 않습니다.

    메시지는 heymoa 가 쓴 문장이고, 바깥 서비스가 준 오류 본문은 `detail` 에 따로 둡니다.
    """

    def __init__(self, message: str, *, detail: str = "") -> None:
        super().__init__(message)
        self.detail = detail


@dataclass(frozen=True, slots=True)
class Transport:
    """외부 호출을 낼 클라이언트입니다. provider마다 인증이 달라 공유하지 않습니다."""

    timeout_seconds: float
    """한 번의 외부 호출 상한입니다. 정책이 정하고 조립이 넘깁니다."""

    transport: Any = None
    """테스트가 갈아끼우는 자리입니다."""

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=self.timeout_seconds, transport=self.transport)


def bearer(token: str) -> str:
    """`Bearer`를 붙입니다. server는 접두 없는 토큰을 줍니다.

    안 붙이면 승인까지 받은 쓰기가 401로 끝납니다.
    """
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
    """HTTP 한 번. 성공 본문만 돌려주고 실패는 `FailureError`로 올립니다.

    `describe`는 provider가 자기 오류 본문을 실패로 옮기는 자리입니다. 없으면
    상태 코드만 나가서 사용자가 무엇을 고쳐야 하는지 모릅니다.
    """
    try:
        async with transport.client() as client:
            response = await client.request(method, url, headers=headers, json=json, params=params)
        if response.status_code in (401, 403):
            raise FailureError(EXPIRED)
        if response.status_code >= 400:
            failure = describe(response.status_code, _lenient(response)) if describe else None
            raise failure or FailureError(f"외부 도구가 {response.status_code}를 돌려줬습니다.")
        # 성공 응답의 파싱 실패는 안 삼킵니다. 빈 값으로 바꾸면 프록시가 200과 함께
        # HTML을 준 상황이 "없습니다"라는 정상 답으로 둔갑합니다.
        parsed: Json = response.json()
        return parsed
    except FailureError:
        raise
    except Exception as exc:
        raise FailureError(f"외부 도구 호출에 실패했습니다: {type(exc).__name__}") from exc


def _lenient(response: httpx.Response) -> Json:
    """오류 응답만 관대하게 읽습니다. 본문이 HTML이면 상태 코드 문구로 떨어집니다."""
    try:
        parsed: Json = response.json()
        return parsed
    except Exception:
        return None


def rows(body: Any) -> list[dict[str, Any]]:
    """딕셔너리 목록을 기대한 자리입니다. 하나라도 아니면 올립니다.

    항목을 조용히 거르면 안 됩니다. 걸러진 오류 본문이 빈 결과 성공으로 나가서
    모델이 "없다"로 읽습니다.
    """
    if not isinstance(body, list) or any(not isinstance(item, dict) for item in body):
        raise FailureError(MALFORMED)
    return body


def as_dict(body: Any) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise FailureError(MALFORMED)
    return body
