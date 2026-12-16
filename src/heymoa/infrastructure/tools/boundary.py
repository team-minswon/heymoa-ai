"""외부 도구 하나의 실패를 격리하는 경계입니다."""

import functools
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from langchain.tools import tool
from langchain_core.tools import BaseTool

from heymoa.application.services.failure_sites import failure_where
from heymoa.infrastructure.external.http import MALFORMED, FailureError
from heymoa.infrastructure.tools.result import ToolResult, failed_with

__all__ = ["ToolReturn", "external_tool"]

logger = logging.getLogger(__name__)

type ToolReturn = tuple[str, ToolResult]
type ToolBody = Callable[..., Awaitable[ToolReturn]]


WRITES_BLOCKED = "이 환경에서는 바깥 서비스에 쓰지 않습니다. 무엇을 만들지까지만 제안하고 멈춥니다."


def external_tool(name: str, *, writes_allowed: bool = True) -> Callable[[ToolBody], BaseTool]:
    """`@tool` 선언과 실패 격리를 한 번에 합니다.

    `FailureError` 와 응답 모양 오류는 실패 결과로 돌려주고, 그 밖의 예외는 로그를 남기고 다시 올립니다.

    Args:
        name: 모델에게 보이는 도구 이름입니다.
        writes_allowed: False 면 요청을 보내지 않고 막았다고 답합니다.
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
                return failed_with(str(exc), detail=exc.detail)
            except (TypeError, AttributeError, LookupError) as error:
                logger.error(
                    "외부 도구 응답을 읽지 못했습니다: tool=%s error_type=%s %s",
                    name,
                    type(error).__name__,
                    failure_where(error),
                )
                return failed_with(MALFORMED)
            except Exception as error:
                _report_unexpected(name, error)
                raise

        return tool(name, response_format="content_and_artifact")(guarded)

    return bind


def _report_unexpected(name: str, error: Exception) -> None:
    logger.error(
        "도구가 예상하지 못한 예외로 끝났습니다: tool=%s error_type=%s %s",
        name,
        type(error).__name__,
        failure_where(error),
    )
