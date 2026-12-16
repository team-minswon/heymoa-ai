"""회의 뒤 분석 자리가 제품 영역 생성을 운영 순서로 태우고, 카세트를 지나는지 봅니다.

게이트웨이 대역의 답이 선별을 통과하는지는 여기서 안 봅니다. 보는 것은 무엇을 어떤 순서로 부르는지와
녹음·재생의 경로입니다.
"""

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from benchmarks.budget.meter import Meter
from benchmarks.cassette.registry import CassetteRegistry
from benchmarks.cassette.store import FileCassette, Mode
from benchmarks.cassette.transport import build_cassette_transport
from benchmarks.meeting.cases import load_cases
from benchmarks.meeting.run import analyze_meeting
from heymoa.application.dto.meeting_analysis.meeting_links import PriorNoteDto
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.identifiers.tsid import Tsid
from heymoa.infrastructure.llm.prompts.source import StaticPrompts
from heymoa.infrastructure.policies.loading import load_policies
from tests.paths import DATASETS
from tests.unit.benchmarks.meeting.gateway import MeetingGateway

CASE = load_cases(DATASETS / "samples" / "synthetic-meeting-proposal-cases-22")[
    "01-deploy-execution"
]
POLICIES = load_policies()
PROMPTS = StaticPrompts(POLICIES.prompt_fallbacks)
ALL = frozenset(AnalysisRegion)


def _models(transport: httpx.AsyncBaseTransport) -> CassetteRegistry:
    return CassetteRegistry(
        "benchmark",
        "http://gateway.benchmark/v1",
        timeout_seconds=5.0,
        providers=("openai",),
        client=httpx.AsyncClient(transport=transport),
    )


def _cassette_models(
    mode: Mode, cassette: FileCassette, gateway: httpx.AsyncBaseTransport | None
) -> CassetteRegistry:
    meter = Meter("bench", 1, budget=None)
    return _models(build_cassette_transport(mode, cassette, gateway, meter=meter))


async def test_회의_뒤_분석은_관계_다듬기와_평가를_부르지_않는다() -> None:
    gateway = MeetingGateway()
    await analyze_meeting(
        CASE,
        ALL,
        policies=POLICIES,
        models=_models(gateway),
        prompts=PROMPTS,
    )
    assert {"LinksOutput", "EvaluationOutput"} & set(gateway.formats) == set()


async def test_안건_해석을_모은_뒤_회의_정리를_한_번_만듭니다() -> None:
    gateway = MeetingGateway()
    await analyze_meeting(
        CASE,
        frozenset({AnalysisRegion.RELATIONS, AnalysisRegion.SUMMARY}),
        policies=POLICIES,
        models=_models(gateway),
        prompts=PROMPTS,
    )
    summary_formats = [name for name in gateway.formats if name != "RelationPairOutput"]
    assert summary_formats == ["SettleOutput", "AgendaProseOutput", "MeetingOverviewOutput"]


async def test_요청한_영역만_결과로_낸다() -> None:
    gateway = MeetingGateway()
    outcomes = await analyze_meeting(
        CASE,
        frozenset({AnalysisRegion.RELATIONS}),
        policies=POLICIES,
        models=_models(gateway),
        prompts=PROMPTS,
    )
    assert [region for region, _ in outcomes] == [AnalysisRegion.RELATIONS]
    assert gateway.formats == ["RelationPairOutput"]


async def test_이전_회의를_주면_임베딩_없이_빈_관계로_측정하지_않습니다() -> None:
    prior = PriorNoteDto(Tsid(7), datetime(2026, 1, 1, tzinfo=UTC), (), (), ())
    case = replace(CASE, inputs=replace(CASE.inputs, prior_notes=(prior,)))
    gateway = MeetingGateway()
    with pytest.raises(ValueError, match="실제 임베딩"):
        await analyze_meeting(
            case, ALL, policies=POLICIES, models=_models(gateway), prompts=PROMPTS
        )
    assert gateway.calls == 0


async def test_재생은_게이트웨이로_안_나간다(tmp_path: Path) -> None:
    cassette = FileCassette(tmp_path)
    recorded = _cassette_models(Mode.RECORD, cassette, MeetingGateway())
    await analyze_meeting(CASE, ALL, policies=POLICIES, models=recorded, prompts=PROMPTS)
    gateway = MeetingGateway()
    replayed = _cassette_models(Mode.REPLAY, cassette, gateway)
    await analyze_meeting(CASE, ALL, policies=POLICIES, models=replayed, prompts=PROMPTS)
    assert gateway.formats == []


async def test_재생은_녹음과_같은_영역_결과를_낸다(tmp_path: Path) -> None:
    cassette = FileCassette(tmp_path)
    recorded = _cassette_models(Mode.RECORD, cassette, MeetingGateway())
    first = await analyze_meeting(CASE, ALL, policies=POLICIES, models=recorded, prompts=PROMPTS)
    replayed = _cassette_models(Mode.REPLAY, cassette, None)
    second = await analyze_meeting(CASE, ALL, policies=POLICIES, models=replayed, prompts=PROMPTS)
    assert [(region, _result_of(outcome)) for region, outcome in second] == [
        (region, _result_of(outcome)) for region, outcome in first
    ]


def _result_of(outcome: object) -> object:
    """결과 버전은 실행마다 새로 매겨 비교에서 뺍니다."""
    return getattr(outcome, "result", outcome)
