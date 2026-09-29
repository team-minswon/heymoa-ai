"""외부 도구 하나의 경계.

요청부터 렌더까지 본문 전체를 여기 안에서 돌립니다. 도구마다 try를 손으로 치면
폭이 제각각이 되어 렌더가 경계 밖에 남고, 그러면 도구 하나의 실패가 턴을 죽입니다.
"""

import functools
import logging
import traceback
from collections.abc import Awaitable, Callable
from typing import Any

from langchain.tools import tool
from langchain_core.tools import BaseTool

from heymoa.infrastructure.external.http import MALFORMED, FailureError
from heymoa.infrastructure.tools.result import ToolResult, failed_with

__all__ = ["ToolReturn", "external_tool", "raise_site"]

logger = logging.getLogger(__name__)

type ToolReturn = tuple[str, ToolResult]
type ToolBody = Callable[..., Awaitable[ToolReturn]]


WRITES_BLOCKED = "이 환경에서는 바깥 서비스에 쓰지 않습니다. 무엇을 만들지까지만 제안하고 멈춥니다."


def external_tool(name: str, *, writes_allowed: bool = True) -> Callable[[ToolBody], BaseTool]:
    """`@tool` 선언과 실패 격리를 한 번에 합니다.

    잡는 범위는 좁습니다. `FailureError`는 보여줄 문구를 이미 갖고 있고,
    `TypeError`·`AttributeError`·`LookupError`는 응답 모양이 틀릴 때 나는 것들입니다.
    그 밖은 우리 버그라 덮지 않고 올립니다. 올리기 전에 어느 도구의 어느 자리였는지 한 줄을
    남깁니다 — 턴 실패 로그에는 도구 이름이 없습니다.

    쓰기 도구는 `writes_allowed` 에 `ToolDeps.external_writes` 를 넘깁니다. 막혀 있으면
    요청을 보내지 않고 막았다고 답합니다.
    """

    def bind(body: ToolBody) -> BaseTool:
        @functools.wraps(body)
        async def guarded(*args: Any, **kwargs: Any) -> ToolReturn:
            if not writes_allowed:
                logger.info("바깥 쓰기를 막았습니다: tool=%s", name)
                return failed_with(WRITES_BLOCKED)
            try:
                return await body(*args, **kwargs)
            except FailureError as exc:
                return failed_with(str(exc))
            except (TypeError, AttributeError, LookupError):
                logger.exception("외부 도구 응답을 읽지 못했습니다: tool=%s", name)
                return failed_with(MALFORMED)
            except Exception as error:
                _report_unexpected(name, error)
                raise

        return tool(name, response_format="content_and_artifact")(guarded)

    return bind


_STACKED: set[tuple[str, str]] = set()
"""스택을 한 번 실은 (도구, 자리)입니다. 같은 자리가 되풀이되면 한 줄만 남깁니다."""


def _report_unexpected(name: str, error: Exception) -> None:
    where = raise_site(error)
    site = (name, where)
    logger.error(
        "도구가 예상하지 못한 예외로 끝났습니다: tool=%s where=%s error_type=%s",
        name,
        where,
        type(error).__name__,
        exc_info=None if site in _STACKED else error,
    )
    _STACKED.add(site)


def raise_site(error: BaseException) -> str:
    """예외가 난 우리 코드 위치입니다. 안쪽 두 프레임이라 공용 검사의 호출자도 보입니다.

    메시지는 싣지 않습니다. 표준 라이브러리의 `ValueError` 는 거절한 입력을 메시지에 담습니다.
    회의 생성(`meeting_generation._raise_site`)과 같은 모양이고, 공용 자리로 합칠 때 하나로 모읍니다.
    """
    sites = [
        f"{frame.f_globals['__name__'].rsplit('.', 1)[-1]}.{frame.f_code.co_name}:{line}"
        for frame, line in traceback.walk_tb(error.__traceback__)
        if str(frame.f_globals.get("__name__", "")).startswith("heymoa.")
    ]
    return ">".join(sites[-2:]) or "unknown"
