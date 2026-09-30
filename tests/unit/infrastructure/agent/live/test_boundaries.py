from collections.abc import Callable
from dataclasses import replace

import httpx
import openai
import pytest
from langchain_core.exceptions import OutputParserException

from tests.unit.infrastructure.agent.live.test_classifier import (
    CapturingModel,
    _classifier,
    _snapshot,
)


class FailingModel(CapturingModel):
    def __init__(self, error: Exception) -> None:
        super().__init__()
        self._error = error

    async def ainvoke(self, messages: object, config: object = None) -> dict[str, object]:
        self.calls += 1
        raise self._error


def _status_error(status: int) -> openai.APIStatusError:
    request = httpx.Request("POST", "http://gateway/v1/chat")
    response = httpx.Response(status, request=request)
    if status == 409:
        return openai.ConflictError("conflict", response=response, body=None)
    if status == 429:
        return openai.RateLimitError("rate limited", response=response, body=None)
    if status >= 500:
        return openai.InternalServerError("server error", response=response, body=None)
    return openai.APIStatusError("request failed", response=response, body=None)


@pytest.mark.asyncio
async def test_snapshot_invariant는_contract_error로_번역하고_model을_호출하지_않는다() -> None:
    model = CapturingModel()
    snapshot = _snapshot()
    snapshot = replace(snapshot, proposals=(replace(snapshot.proposals[0], content=""),))

    with pytest.raises(Exception) as caught:
        await _classifier(model).classify(snapshot, run_key="attempt_1")

    assert type(caught.value).__name__ == "LiveContractError"
    assert type(caught.value.__cause__).__name__ == "SnapshotValidationError"
    assert model.calls == 0


@pytest.mark.asyncio
async def test_parser_error는_모델_retryable_error로_번역한다() -> None:
    error = OutputParserException("invalid structured output")

    with pytest.raises(Exception) as caught:
        await _classifier(FailingModel(error)).classify(_snapshot(), run_key="attempt_1")

    assert type(caught.value).__name__ == "LiveModelRetryableError"
    assert caught.value.__cause__ is error


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "make_error",
    [
        lambda: openai.APIConnectionError(request=httpx.Request("POST", "http://x")),
        lambda: openai.APITimeoutError(request=httpx.Request("POST", "http://x")),
        lambda: _status_error(408),
        lambda: _status_error(409),
        lambda: _status_error(429),
        lambda: _status_error(500),
    ],
)
async def test_provider_transient_failure는_모델_retryable_error로_번역한다(
    make_error: Callable[[], Exception],
) -> None:
    error = make_error()

    with pytest.raises(Exception) as caught:
        await _classifier(FailingModel(error)).classify(_snapshot(), run_key="attempt_1")

    assert type(caught.value).__name__ == "LiveModelRetryableError"
    assert caught.value.__cause__ is error


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [RuntimeError("bug"), ValueError("bug"), _status_error(400)],
)
async def test_비일시_failure는_원본을_그대로_전파한다(error: Exception) -> None:
    with pytest.raises(type(error)) as caught:
        await _classifier(FailingModel(error)).classify(_snapshot(), run_key="attempt_1")

    assert caught.value is error
