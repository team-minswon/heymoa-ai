"""판정자 클라이언트를 세웁니다. **서비스가 나가는 경로를 안 지납니다.**

`ModelRegistry` 를 쓰지 않는 이유가 둘입니다.

- **튜닝 손잡이에서 떼어냅니다**(APP-236). `reasoning_effort` 처럼 우리가 바꿔가며 재는 값이
  자에도 물리면 자와 대상이 함께 움직여서 비교가 무의미해집니다
- **허용 provider 목록을 안 지납니다.** 판정자는 무엇을 재는가에 속하지 서비스가 어디로
  나가는가에 속하지 않습니다. 그 목록은 회의 전사가 나가도 되는 범위라, 다른 family 를 쓰는
  판정자를 위해 넓히면 통제선이 반대로 움직입니다

판정자가 보는 것이 무엇인지(픽스처인지 실데이터인지)는 부르는 쪽이 함께 적습니다.

**판정자 답을 받는 자리도 여기 하나입니다.** 등급 판정자와 주장 판정 과제가 같은 도구 호출 배선으로 구조화
출력을 받아, provider 응답 규약이 바뀌면 `ask_judge` 한 곳만 고칩니다.
"""

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage
from langchain_openai import ChatOpenAI
from pydantic import BaseModel

from benchmarks.budget.ledger import Role
from benchmarks.budget.meter import Meter
from benchmarks.cassette.calls import ModelCalls
from benchmarks.cassette.store import FileCassette
from benchmarks.cassette.transport import Touched
from benchmarks.settings import JudgeSettings
from heymoa.infrastructure.config.settings import LlmSettings

__all__ = [
    "JudgeAnswer",
    "ask_judge",
    "build_gateway_judge",
    "build_judge_model",
    "open_judge_http",
]


@asynccontextmanager
async def open_judge_http(
    recordings: Path, meter: Meter, calls: ModelCalls, touched: Touched
) -> AsyncIterator[httpx.AsyncClient]:
    """판정자 호출이 지나는 http 클라이언트입니다. 응답은 `recordings` 폴더의 녹음을 거치고 판정자 자리로 셉니다."""
    transport = calls.build_transport(
        FileCassette(recordings), touched, meter=meter, role=Role.JUDGE
    )
    async with httpx.AsyncClient(transport=transport) as client:
        yield client


def build_gateway_judge(client: httpx.AsyncClient, judge: JudgeSettings) -> ChatOpenAI:
    """설정의 판정자를 게이트웨이 주소·키로 세웁니다. 재시도는 계측이 한 번으로 세도록 끕니다."""
    settings = LlmSettings()
    return build_judge_model(
        judge.model,
        settings.api_key.get_secret_value() or "benchmark",
        settings.base_url,
        timeout_seconds=judge.timeout_seconds,
        max_retries=0,
        http_async_client=client,
    )


@dataclass(frozen=True, slots=True)
class JudgeAnswer[T: BaseModel]:
    """판정자 답 한 번입니다. 형식에 맞으면 `output`, 아니면 `error` 가 있습니다."""

    output: T | None
    error: str
    raw: dict[str, Any] | None
    """판정자가 낸 도구 인자 그대로입니다. 형식이 틀려도 남습니다."""


async def ask_judge[T: BaseModel](
    model: BaseChatModel, schema: type[T], messages: Sequence[BaseMessage]
) -> JudgeAnswer[T]:
    """판정자에게 메시지를 보내고 도구 호출 하나로 `schema` 모양의 답을 받습니다.

    형식이 틀린 답은 예외 대신 `error` 로 돌려줍니다. 호출 자체의 실패(네트워크·시간 초과)는 올려 보냅니다.
    """
    structured = model.with_structured_output(
        schema, method="function_calling", strict=False, include_raw=True
    )
    response = await structured.ainvoke(list(messages))
    body = response if isinstance(response, dict) else {}
    raw = _tool_arguments(body.get("raw"))
    parsed = body.get("parsed")
    if isinstance(parsed, schema):
        return JudgeAnswer(parsed, "", raw)
    error = body.get("parsing_error") or type(response).__name__
    return JudgeAnswer(None, f"판정 형식이 아닙니다: {error}", raw)


def _tool_arguments(message: Any) -> dict[str, Any] | None:
    calls = getattr(message, "tool_calls", None) or []
    return dict(calls[0]["args"]) if calls else None


def build_judge_model(
    model: str,
    api_key: str,
    base_url: str,
    *,
    timeout_seconds: float,
    max_retries: int | None = None,
    http_async_client: httpx.AsyncClient | None = None,
) -> ChatOpenAI:
    """게이트웨이로 나가되 서비스 쪽 인자를 아무것도 안 싣습니다.

    Args:
        http_async_client: 실험이 계측 transport 를 끼울 자리입니다. 비면 SDK 기본 클라이언트입니다.
    """
    retries = {} if max_retries is None else {"max_retries": max_retries}
    client = {} if http_async_client is None else {"http_async_client": http_async_client}
    return ChatOpenAI(
        model=model,
        api_key=api_key,
        base_url=base_url,
        timeout=timeout_seconds,
        **retries,
        **client,
    )
