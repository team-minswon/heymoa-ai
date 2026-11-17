"""실제 SDK가 스트림 실패를 넘기는 모양으로 유한 재시도를 확인합니다."""

import json
import logging
import re
from typing import Any

import httpx
import openai
import pytest
from langchain_core.exceptions import OutputParserException
from tests.unit.benchmarks.gateway import StructuredGateway
from tests.unit.infrastructure.agent.meeting_analysis.test_meeting_model import assignments_call

from heymoa.application.dto.meeting_analysis.assignment import AssignmentDraftsDto
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.meeting_analysis import MeetingModelBlockedError
from heymoa.infrastructure.agent.analysis.meeting import build_meeting_models
from heymoa.infrastructure.llm.gateway.failures import GatewayStreamStoppedError
from heymoa.infrastructure.llm.prompts.source import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.rendering.meeting_summary import SummaryPhrases


class Gateway(StructuredGateway):
    def __init__(self, broken: str, failures: int = 1) -> None:
        super().__init__({"assignments": []})
        self.broken = broken
        self.failures = failures

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        response = await super().handle_async_request(request)
        if self.calls > self.failures:
            return response
        if self.broken == "truncated":
            return _stream(response.content.split(b"event: response.completed")[0])
        if self.broken == "empty":
            return _stream(b"")
        if self.broken == "refusal":
            events = [
                json.loads(chunk.split(b"data: ", 1)[1])
                for chunk in response.content.split(b"\n\n")
                if chunk
            ]
            events.insert(
                2,
                {
                    "type": "response.refusal.done",
                    "output_index": 0,
                    "content_index": 0,
                    "item_id": "msg-fixed",
                    "refusal": "private-meeting-input",
                },
            )
            refused = [{"type": "refusal", "refusal": "private-meeting-input"}]
            for number, chunk_event in enumerate(events, 1):
                chunk_event["sequence_number"] = number
                if chunk_event["type"] == "response.output_text.delta":
                    chunk_event["type"] = "response.refusal.delta"
                    chunk_event["delta"] = "private-meeting-input"
                elif chunk_event["type"] == "response.output_item.done":
                    chunk_event["item"]["content"] = refused
                elif chunk_event["type"] == "response.completed":
                    chunk_event["response"]["output"][0]["content"] = refused
            return _stream(
                "".join(
                    f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events
                ).encode()
            )
        if self.broken == "incomplete":
            return _stream(
                response.content.replace(b"response.completed", b"response.incomplete").replace(
                    b'"status": "completed"', b'"status": "incomplete"'
                )
            )
        if self.broken in {"failed", "blocked"}:
            event: dict[str, Any] = {
                "type": "response.failed",
                "response": {
                    "id": "resp-failed",
                    "status": "failed",
                    "error": {"code": "invalid_prompt", "message": "probe"},
                },
            }
            if self.broken == "blocked":
                event["response"]["incomplete_details"] = {"reason": "content_filter"}
                event["response"]["error"]["message"] = "private-meeting-input"
        else:
            error: dict[str, object] = {"code": "invalid_prompt", "message": "probe"}
            if self.broken == "permission":
                error["code"] = 401
            if self.broken == "invalid_request":
                error["metadata"] = {"error_type": "invalid_request"}
            event = {"type": "error", "error": error}
        return _stream(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode())


def _stream(content: bytes) -> httpx.Response:
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=content)


async def _call(gateway: Gateway, meeting: MeetingInputDto) -> AssignmentDraftsDto:
    policies = load_policies()
    retry = policies.meeting_analysis.retry.model_copy(
        update={"initial_backoff_seconds": 0, "max_backoff_seconds": 0}
    )
    async with httpx.AsyncClient(transport=gateway) as client:
        models = ModelRegistry(
            "test",
            "http://gateway.test/v1",
            timeout_seconds=5,
            providers=("openai",),
            http_client=client,
        )
        generator = build_meeting_models(
            policies.meeting_analysis.model_copy(update={"retry": retry}),
            models,
            StaticPrompts(policies.prompt_fallbacks),
            summary=SummaryPhrases.from_phrases(policies.phrases, policies.language),
        )
        return await generator.assignments.generate_assignments(
            assignments_call(meeting), Tsid(401)
        )


@pytest.mark.parametrize("broken", ["empty", "truncated", "incomplete"])
async def test_실제_스트림의_일시적_실패는_다음_정상_응답으로_복구합니다(
    meeting: MeetingInputDto, broken: str
) -> None:
    gateway = Gateway(broken)
    result = await _call(gateway, meeting)
    assert (result, gateway.calls) == (AssignmentDraftsDto(()), 2)


async def test_잘린_스트림의_JSON이_유효해도_완료_응답_없이는_성공하지_않습니다(
    meeting: MeetingInputDto,
) -> None:
    gateway = Gateway("truncated", failures=10)
    with pytest.raises(OutputParserException):
        await _call(gateway, meeting)
    assert gateway.calls == load_policies().meeting_analysis.retry.max_attempts


@pytest.mark.parametrize("broken", ["permission", "invalid_request", "invalid_prompt", "failed"])
async def test_권한_거부와_명시적_요청_오류는_다시_보내지_않습니다(
    meeting: MeetingInputDto, broken: str
) -> None:
    gateway = Gateway(broken)
    with pytest.raises((openai.APIError, GatewayStreamStoppedError)):
        await _call(gateway, meeting)
    assert gateway.calls == 1


@pytest.mark.parametrize("broken", ["blocked", "refusal"])
async def test_차단_스트림은_한_번만_호출하고_원문_없는_ERROR를_남깁니다(
    meeting: MeetingInputDto, caplog: pytest.LogCaptureFixture, broken: str
) -> None:
    gateway = Gateway(broken)
    with pytest.raises(MeetingModelBlockedError):
        await _call(gateway, meeting)
    errors = [record for record in caplog.records if record.levelno == logging.ERROR]
    assert (
        gateway.calls,
        len(errors),
        "error_type=MODERATION_BLOCKED" in errors[0].getMessage(),
        "private-meeting-input" in caplog.text,
    ) == (1, 1, True, False)


async def test_파싱_실패_후_복구해도_실패한_응답의_토큰을_합산합니다(
    meeting: MeetingInputDto, caplog: pytest.LogCaptureFixture
) -> None:
    class InvalidThenValid(Gateway):
        def _reply(self, schema: str) -> object:
            return {"assignments": None} if self.calls == 1 else {"assignments": []}

    with caplog.at_level(logging.INFO, logger="heymoa.infrastructure.observability.metrics"):
        await _call(InvalidThenValid("unused", failures=0), meeting)
    message = next(
        record.getMessage()
        for record in caplog.records
        if "feature=meeting_assignments " in record.getMessage()
    )
    fields = dict(re.findall(r"(\w+)=([^ ]+)", message))

    assert (
        fields["prefill_tokens"],
        fields["cache_read_tokens"],
        fields["output_tokens"],
    ) == ("200", "80", "40")
