"""외부 provider를 부르는 공통 경로.

**실패는 `FailureError`로 올립니다.** provider 모듈 안에서만 살고, 각 도구가 경계에서
잡아 `ToolResult`로 바꿉니다. 밖으로 나가면 `ToolNode`가 다시 던져서 턴이 죽습니다.
"""

from collections.abc import Callable
from typing import Any

from langchain.tools import ToolRuntime

from heymoa_ai.infrastructure.chat.runtime import ChatContext
from heymoa_ai.infrastructure.chat.tools.types import ChatDeps

__all__ = ["EXPIRED", "FailureError", "bearer", "request"]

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
    describe: Callable[[int, Any], str] | None = None,
) -> Any:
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
            body = _body(response)
            detail = describe(response.status_code, body) if describe else ""
            raise FailureError(detail or f"외부 도구가 {response.status_code}를 돌려줬습니다.")
        return _body(response)
    except FailureError:
        raise
    except Exception as exc:
        raise FailureError(f"외부 도구 호출에 실패했습니다: {type(exc).__name__}") from exc


def _body(response: Any) -> Any:
    """본문이 JSON이 아니어도 여기서 안 터집니다. 오류 응답이 HTML인 경우가 있습니다."""
    try:
        return response.json()
    except Exception:
        return None
