"""외부 provider를 부르는 공통 경로.

**실패는 `FailureError`로 올립니다.** provider 모듈 안에서만 살고, 각 도구가 경계에서
잡아 `ToolResult`로 바꿉니다. 밖으로 나가면 `ToolNode`가 다시 던져서 턴이 죽습니다.
"""

from collections.abc import Callable
from typing import Any

import httpx
from langchain.tools import ToolRuntime

from heymoa_ai.infrastructure.chat.runtime import ChatContext
from heymoa_ai.infrastructure.chat.tools.types import ChatDeps

type Json = dict[str, "Json"] | list["Json"] | str | int | float | bool | None
"""JSON 본문입니다. provider마다 모양이 달라서 이 이상 좁힐 수 없습니다."""

__all__ = [
    "EXPIRED",
    "MALFORMED",
    "FailureError",
    "Json",
    "as_dict",
    "bearer",
    "request",
    "rows",
]

MALFORMED = "외부 도구가 예상과 다른 응답을 줬습니다."
"""**모양이 틀린 성공 응답을 빈 결과로 만들지 않습니다.**

프록시가 200과 함께 `{"message": "upstream error"}`를 주면 목록 자리에 딕셔너리가
옵니다. 그걸 빈 목록으로 치환하면 외부 장애가 "저장소가 없습니다"로 보입니다.
"""

EXPIRED = "연동이 만료됐습니다. 워크스페이스 설정에서 다시 연결해 주세요."
"""401·403의 사용자 문구입니다. **어느 provider든 같습니다** — 유저가 할 일이 같습니다."""


class FailureError(Exception):
    """사용자에게 보여줄 실패입니다. provider 모듈 밖으로 나가지 않습니다."""


def bearer(runtime: ToolRuntime[ChatContext], provider: str) -> str:
    """`toolCredentials`에서 꺼내 `Bearer`를 붙입니다. **모델이 못 정하는 값입니다.**

    **server는 raw access token을 줍니다** (heymoa-server `GetToolAccessTokenHandler` 실측:
    `tokenEncryptor.decrypt(...)` 또는 refresh grant의 `accessToken` — 접두 없음).
    Linear·GitHub 둘 다 OAuth 토큰은 `Authorization: Bearer <token>`을 요구하므로
    여기서 붙입니다. 안 붙이면 **승인까지 받은 이슈 생성이 401로 끝납니다.**
    """
    token = runtime.context.turn.credentials.get(provider, "")
    return f"Bearer {token}" if token else ""


async def request(
    deps: ChatDeps,
    method: str,
    url: str,
    *,
    headers: dict[str, str],
    json: dict[str, object] | None = None,
    params: dict[str, str] | None = None,
    describe: Callable[[int, Json], str] | None = None,
) -> Json:
    """HTTP 한 번. 성공 본문만 돌려주고 실패는 `FailureError`로 올립니다.

    `describe`는 **provider가 자기 오류 본문을 사람 말로 옮기는 자리**입니다. 없으면
    상태 코드만 나가서 사용자가 무엇을 고쳐야 하는지 모릅니다 — GitHub이 그랬습니다.
    """
    try:
        async with deps.external_client() as client:
            response = await client.request(method, url, headers=headers, json=json, params=params)
        if response.status_code in (401, 403):
            raise FailureError(EXPIRED)
        if response.status_code >= 400:
            detail = describe(response.status_code, _lenient(response)) if describe else ""
            raise FailureError(detail or f"외부 도구가 {response.status_code}를 돌려줬습니다.")
        # **성공 응답의 파싱 실패는 삼키지 않습니다.** `None`으로 돌려주면 호출부가
        # 빈 객체·목록으로 치환해서, 프록시가 200과 함께 HTML을 준 상황이
        # "팀이 없습니다"·"저장소가 없습니다"로 보입니다. 외부 장애가 정상 응답으로
        # 둔갑하는 것이 Linear의 거짓 빈 결과와 같은 종류입니다.
        # `httpx`가 `Any`를 주므로 여기서 우리 타입으로 좁힙니다. 실제 모양은
        # provider가 정하고, 꺼내 쓰는 쪽(`as_dict`·`rows`)이 다시 확인합니다.
        parsed: Json = response.json()
        return parsed
    except FailureError:
        raise
    except Exception as exc:
        raise FailureError(f"외부 도구 호출에 실패했습니다: {type(exc).__name__}") from exc


def _lenient(response: httpx.Response) -> Json:
    """오류 응답만 관대하게 읽습니다. 여기서는 본문이 HTML이어도 `describe`가
    빈 문자열을 내고 상태 코드 문구로 떨어지면 됩니다."""
    try:
        parsed: Json = response.json()
        return parsed
    except Exception:
        return None


def rows(body: Any) -> list[dict[str, Any]]:
    """딕셔너리 목록을 기대한 자리입니다. 하나라도 아니면 `FailureError`로 올립니다.

    **항목을 조용히 거르지 않습니다.** 렌더 자리에서 `if isinstance(item, dict)`로
    걸러내면 `["upstream error"]` 같은 응답이 빈 문자열 성공으로 나가서, 모델이
    "결과가 없다"로 읽습니다. 바깥 목록만 보고 안쪽을 안 보면 같은 은폐가 한 겹
    안쪽에 남습니다 — 리뷰에서 세 회차 연속으로 같은 종류가 나온 자리입니다.
    """
    if not isinstance(body, list) or any(not isinstance(item, dict) for item in body):
        raise FailureError(MALFORMED)
    return body


def as_dict(body: Any) -> dict[str, Any]:
    """딕셔너리를 기대한 자리입니다. 아니면 `FailureError`로 올립니다."""
    if not isinstance(body, dict):
        raise FailureError(MALFORMED)
    return body
