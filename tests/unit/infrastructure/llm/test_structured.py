"""구조화 출력 판독이 한 벌입니다. 거절은 어느 호출 자리에서든 같은 실패 코드로 나옵니다."""

from collections.abc import Callable
from typing import Any

import httpx
import openai
import pytest
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import AIMessage
from pydantic import BaseModel

from heymoa.infrastructure.agent.agendas.settler import _parse_output
from heymoa.infrastructure.agent.analysis.meeting.call import _output_reader
from heymoa.infrastructure.agent.analysis.note_reconnection import _read_result
from heymoa.infrastructure.agent.live.graph import _parse_response
from heymoa.infrastructure.agent.live.link.relate_call import _read_checks
from heymoa.infrastructure.agent.live.precision import _parsed
from heymoa.infrastructure.llm.gateway.failures import FailureKind, translate
from heymoa.infrastructure.llm.structured import read_structured


class _Answer(BaseModel):
    text: str


def _envelope(raw: AIMessage, parsed: object = None, error: Exception | None = None) -> Any:
    return {"raw": raw, "parsed": parsed, "parsing_error": error}


REFUSED = _envelope(AIMessage(content="", additional_kwargs={"refusal": "답할 수 없습니다"}))
COMPLETED = {"model_provider": "openai", "status": "completed"}

READERS: dict[str, Callable[[Any], object]] = {
    "회의 분석": _output_reader(_Answer, lambda answer: answer, lambda usage, run: None),
    "노트 재연결": _read_result,
    "안건 정리": _parse_output,
    "실시간 관계": _read_checks,
    "실시간 추출": _parse_response,
    "실시간 판정": _parsed,
}


@pytest.mark.parametrize("read", READERS.values(), ids=READERS.keys())
def test_거절은_모든_호출_자리에서_차단_코드입니다(read: Callable[[Any], object]) -> None:
    with pytest.raises(Exception) as caught:
        read(REFUSED)

    assert translate(caught.value).kind is FailureKind.MODERATION_BLOCKED


def test_끝까지_오지_않은_응답은_파싱_실패입니다() -> None:
    raw = AIMessage(
        content="", response_metadata={"model_provider": "openai", "status": "incomplete"}
    )

    with pytest.raises(OutputParserException):
        read_structured(_envelope(raw, parsed={"text": "반쪽"}))


def test_스트림_중_API_오류는_감싸지_않고_그대로_올립니다() -> None:
    error = openai.APIError(
        "credits exhausted", httpx.Request("POST", "https://gw.example"), body={"code": 402}
    )

    with pytest.raises(openai.APIError):
        read_structured(_envelope(AIMessage(content="", response_metadata=COMPLETED), error=error))


def test_미완료여도_실린_API_오류를_먼저_올립니다() -> None:
    error = openai.APIError(
        "credits exhausted", httpx.Request("POST", "https://gw.example"), body={"code": 402}
    )
    raw = AIMessage(
        content="", response_metadata={"model_provider": "openai", "status": "incomplete"}
    )

    with pytest.raises(openai.APIError):
        read_structured(_envelope(raw, error=error))


def test_정상_응답은_모델이_낸_값을_돌려줍니다() -> None:
    raw = AIMessage(content="", response_metadata=COMPLETED)

    assert read_structured(_envelope(raw, parsed={"text": "답"})) == {"text": "답"}
