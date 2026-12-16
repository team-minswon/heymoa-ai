"""답 누락을 무관 판정으로 받아들이는 경로를 실제 SDK와 그래프로 검증합니다."""

from typing import Any

import httpx
import pytest
from tests.unit.benchmarks.gateway import StructuredGateway
from tests.unit.infrastructure.agent.meeting_analysis.test_link_graph import (
    POLICY,
    Embedder,
    _with_prior,
)
from tests.unit.infrastructure.agent.meeting_analysis.test_within_relation_graph import _meeting

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.infrastructure.agent.analysis.link_graph import LangGraphMeetingLinker
from heymoa.infrastructure.agent.analysis.meeting import build_meeting_models
from heymoa.infrastructure.llm.prompts.source import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.rendering.meeting_summary import SummaryPhrases


def _negative(label: str) -> dict[str, str]:
    return {
        "h": label,
        "same_target": "아니오",
        "team_decided": "모름",
        "incompatible": "아니오",
        "replaces": "아니오",
        "cancels": "아니오",
        "closed": "아니오",
        "continues": "아니오",
        "reason": "다른 대상에 관한 결정입니다.",
    }


class Gateway(StructuredGateway):
    def __init__(self, replies: dict[str, dict[str, Any]]) -> None:
        super().__init__()
        self.replies = replies

    def _reply(self, schema: str) -> object:
        return self.replies[schema]


async def _analyze(
    meeting: MeetingInputDto, replies: dict[str, dict[str, Any]]
) -> tuple[int, int, int, int]:
    policies = load_policies()
    retry = policies.meeting_analysis.retry.model_copy(
        update={"initial_backoff_seconds": 0, "max_backoff_seconds": 0}
    )
    async with httpx.AsyncClient(transport=Gateway(replies)) as client:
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
        report = await LangGraphMeetingLinker(
            generator.links, Embedder(), POLICY, 4
        ).analyze_meetings(meeting, Tsid(91))
    return len(report.links), report.completed, report.failed, report.checked


@pytest.mark.parametrize(
    "answers",
    [[], [_negative("H1")], [_negative("H1")] * 3],
    ids=["empty", "missing-H2-H3", "duplicate-H1"],
)
async def test_같은_회의_쌍의_누락된_답은_정상_무관_판정으로_세지_않습니다(
    meeting: MeetingInputDto, answers: list[dict[str, str]]
) -> None:
    assert await _analyze(_meeting(meeting), {"RelationPairOutput": {"answers": answers}}) == (
        0,
        0,
        1,
        0,
    )


@pytest.mark.parametrize("stage", ["candidate", "verify"])
async def test_이전_회의의_누락된_답은_정상_무관_판정으로_세지_않습니다(
    meeting: MeetingInputDto, stage: str
) -> None:
    items = (
        []
        if stage == "candidate"
        else [{"p": "P1", "c": "C1", "fate": "이어짐", "reason": "같은 대상의 다음 논의입니다."}]
    )
    expected = (0, 0, 1, 0) if stage == "candidate" else (0, 1, 1, 0)
    assert (
        await _analyze(
            _with_prior(_meeting(meeting, 1)),
            {"LinkCandidateOutput": {"items": items}, "RelationPairOutput": {"answers": []}},
        )
        == expected
    )


async def test_모든_쌍을_명시적으로_부정한_답은_정상_빈_판정입니다(
    meeting: MeetingInputDto,
) -> None:
    assert await _analyze(
        _meeting(meeting),
        {"RelationPairOutput": {"answers": [_negative(f"H{n}") for n in range(1, 4)]}},
    ) == (0, 1, 0, 1)


async def test_이전_후보를_명시적으로_새항목이라_판정하면_검증_없이_끝납니다(
    meeting: MeetingInputDto,
) -> None:
    assert await _analyze(
        _with_prior(_meeting(meeting, 1)),
        {
            "LinkCandidateOutput": {
                "items": [{"p": "P1", "c": "없음", "fate": "새항목", "reason": "다른 대상입니다."}]
            }
        },
    ) == (0, 1, 0, 1)
