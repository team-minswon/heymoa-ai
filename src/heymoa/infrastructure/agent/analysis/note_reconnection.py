import asyncio

from langchain_core.exceptions import OutputParserException
from langchain_core.messages import HumanMessage

from heymoa.application.dto.note_reconnection import NoteReconnection, ReconnectionResult
from heymoa.application.interfaces.note_reconnection import ReconnectorUnavailableError
from heymoa.application.policies.meeting_analysis import MeetingAnalysisPolicy, require_input_budget
from heymoa.infrastructure.llm.failures import FailureKind, translate
from heymoa.infrastructure.llm.prompts import PromptSource, call_linked
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.llm.template import assemble
from heymoa.infrastructure.observability import ABORTED, ERROR, MODEL, OK, measure
from heymoa.infrastructure.server.schemas.note_reconnections import (
    ReconnectionInputBody,
    ReconnectionResultBody,
)

__all__ = ["LangChainNoteReconnector"]


_UNAVAILABLE = frozenset(
    {
        FailureKind.MODEL_UNAVAILABLE,
        FailureKind.PROVIDER_BUSY,
        FailureKind.TIMEOUT,
        FailureKind.CONNECTION,
    }
)
"""기다리면 답이 달라지는 갈래입니다. 출력 형식 실패는 같은 입력에 되풀이되기 쉬워 여기 없습니다."""


class LangChainNoteReconnector:
    def __init__(
        self, policy: MeetingAnalysisPolicy, models: ModelRegistry, prompts: PromptSource
    ) -> None:
        self._policy = policy
        self._models = models
        self._prompts = prompts

    async def reconnect(self, inputs: NoteReconnection) -> ReconnectionResult:
        rendered = ReconnectionInputBody.from_input(inputs).model_dump_json()
        require_input_budget(rendered, self._policy)
        with measure("note_deletion_reconnection", inputs.request_id) as metrics:
            try:
                with metrics.stage(MODEL):
                    result = await self._invoke(inputs.request_id, rendered)
                raw = result.get("raw") if isinstance(result, dict) else None
                metrics.record_usage(getattr(raw, "usage_metadata", None), getattr(raw, "id", None))
                answer = _read_result(result)
            except asyncio.CancelledError:
                metrics.outcome = ABORTED
                raise
            except Exception as error:
                metrics.outcome = ERROR
                if translate(error).kind in _UNAVAILABLE:
                    raise ReconnectorUnavailableError(type(error).__name__) from error
                raise
            metrics.outcome = OK
            metrics.mark_output()
            return answer

    async def _invoke(self, request_id: str, rendered: str) -> object:
        spec = self._policy.deletion_reconnection
        prompt = await self._prompts.resolve(spec.prompt)
        model = self._models.chat_model(spec, max_retries=0)
        runnable = model.with_structured_output(
            {
                "name": "NoteDeletionReconnection",
                "schema": ReconnectionResultBody.model_json_schema(),
            },
            method="json_schema",
            include_raw=True,
        )
        messages = assemble(prompt.text, {"input": rendered}, trailing=HumanMessage)
        async with asyncio.timeout(spec.timeout_seconds):
            return await call_linked(
                runnable,
                prompt,
                *messages,
                (),
                {
                    "run_name": "note-deletion-reconnection",
                    "metadata": {"request_id": request_id, "prompt_version": prompt.version},
                },
            )


def _read_result(response: object) -> ReconnectionResult:
    if not isinstance(response, dict) or response.get("parsing_error") is not None:
        raise OutputParserException("재연결 결과를 읽지 못했습니다")
    metadata = getattr(response.get("raw"), "response_metadata", {})
    if metadata.get("model_provider") == "openai" and metadata.get("status") != "completed":
        raise OutputParserException("재연결 모델 응답이 끝까지 도착하지 않았습니다")
    parsed = response.get("parsed")
    if parsed is None:
        raise OutputParserException("재연결 모델 결과가 없습니다")
    return ReconnectionResultBody.model_validate(parsed).to_result()
