"""도구 경계가 모르는 예외를 조용히 흘려보내지 않는가.

경계가 잡지 않는 예외는 턴을 끝냅니다. 그 전에 어느 도구의 어느 자리였는지 한 줄이 남아야,
턴 실패 로그 하나만 보고 원인을 찾아 헤매지 않습니다.
"""

import logging

import pytest

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.infrastructure.tools.boundary import ToolReturn, external_tool

LOGGER = "heymoa.infrastructure.tools.boundary"


async def _explode(value: str) -> ToolReturn:
    """시험용 도구입니다. 우리 코드 안에서 경계가 모르는 `ValueError` 가 납니다."""
    parse_tsid(value)
    raise AssertionError("닿지 않습니다")


async def _explode_again(value: str) -> ToolReturn:
    """시험용 도구입니다. 위와 다른 자리에서 터집니다."""
    raise RuntimeError(value)


async def test_모르는_예외는_도구와_자리를_남기고_올린다(caplog: pytest.LogCaptureFixture) -> None:
    tool = external_tool("explode")(_explode)

    with caplog.at_level(logging.ERROR, logger=LOGGER), pytest.raises(ValueError):
        await tool.ainvoke({"value": "bad"})

    assert "tool=explode error_type=ValueError where=tsid.parse_tsid:" in caplog.text


async def test_같은_자리의_두_번째부터는_스택을_싣지_않는다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    tool = external_tool("explode_again")(_explode_again)

    with caplog.at_level(logging.ERROR, logger=LOGGER):
        for value in ("bad", "worse"):
            with pytest.raises(RuntimeError):
                await tool.ainvoke({"value": value})

    assert ["Traceback" in message for message in caplog.messages] == [True, False]
