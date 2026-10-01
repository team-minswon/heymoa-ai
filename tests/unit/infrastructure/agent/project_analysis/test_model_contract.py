import json
from typing import Any
from unittest.mock import Mock

import httpx
import pytest
from openai import BadRequestError
from tests.unit.application.meeting_analysis import conftest as meetings
from tests.unit.application.project_analysis import test_values as values

from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.dto.project_analysis.input import ProjectSnapshot
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.agent.analysis.meeting import LangChainMeetingGenerator
from heymoa.infrastructure.agent.analysis.project import LangChainProjectGenerator
from heymoa.infrastructure.llm.models import ClientOptions, build
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import load_policies

meeting = meetings.meeting
snapshot = values.snapshot


@pytest.mark.parametrize("purpose", ["relations", "evaluation", "concept_summary"])
async def test_실제_모델_HTTP는_strict_없이_출력_스키마를_전달합니다(
    meeting: MeetingInput, snapshot: ProjectSnapshot, purpose: str
) -> None:
    sent: dict[str, Any] = {}

    def capture(request: httpx.Request) -> httpx.Response:
        sent.update(json.loads(request.content))
        return httpx.Response(400, json={"error": {"message": "fixture", "type": "fixture"}})

    policies = load_policies()
    policy = (
        policies.meeting_analysis
        if purpose in ("relations", "evaluation")
        else policies.project_analysis
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(capture)) as client:
        model = build(
            ClientOptions.of(getattr(policy, purpose), ("fixture",), max_retries=0),
            "sk-test",
            "https://gateway.invalid",
            timeout_seconds=1,
            http_async_client=client,
        )
        registry = Mock(spec=ModelRegistry)
        registry.chat_model.return_value = model
        prompts = StaticPrompts(policies.prompt_fallbacks)
        with pytest.raises(BadRequestError):
            if purpose in ("relations", "evaluation"):
                await LangChainMeetingGenerator(
                    policies.meeting_analysis,
                    registry,
                    prompts,
                    decision=policies.live.judge.criteria[ProposalKind.DECISION],
                ).generate_region(meeting, AnalysisRegion(purpose.upper()), Tsid(500))
            else:
                await LangChainProjectGenerator(
                    policies.project_analysis, registry, prompts
                ).summarize(snapshot, Tsid(500))
    output = sent["text"]["format"]
    assert output["type"] == "json_schema" and "strict" not in output
    assert output["schema"]["properties"] and output["schema"]["required"]
