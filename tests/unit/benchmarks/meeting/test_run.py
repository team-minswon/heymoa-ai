"""회의 뒤 분석 자리가 제품 영역 생성을 운영 순서로 태우고, 카세트를 지나는지 봅니다.

게이트웨이 대역의 답이 선별을 통과하는지는 여기서 안 봅니다. 보는 것은 무엇을 어떤 순서로 부르는지와
녹음·재생의 경로입니다.
"""

from pathlib import Path

import httpx

from benchmarks.budget.meter import Meter
from benchmarks.cassette.registry import CassetteRegistry
from benchmarks.cassette.store import FileCassette, Mode
from benchmarks.cassette.transport import build_cassette_transport
from benchmarks.meeting.cases import load_cases
from benchmarks.meeting.run import analyze_meeting
from benchmarks.settings import DEFAULT_SETTINGS, MeetingSettings, load_settings
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion, RegionFailure
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.policies.loading import load_policies
from tests.paths import DATASETS
from tests.unit.benchmarks.meeting.gateway import MeetingGateway

CASE = load_cases(DATASETS / "samples" / "synthetic-meeting-proposal-cases-22")[
    "01-deploy-execution"
]
POLICIES = load_policies()
PROMPTS = StaticPrompts(POLICIES.prompt_fallbacks)
ALL = frozenset(AnalysisRegion)
MEETING = load_settings(DEFAULT_SETTINGS).meeting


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


async def test_안건_요약을_끄면_영역_셋의_호출을_한_번씩_부른다() -> None:
    """평가는 관계와 함께 돌아 호출 순서는 매번 다릅니다."""
    gateway = MeetingGateway()
    await analyze_meeting(
        CASE,
        ALL,
        policies=POLICIES,
        models=_models(gateway),
        prompts=PROMPTS,
        meeting=MeetingSettings(agenda_summary=False, summary_relations=False),
    )
    assert sorted(gateway.formats) == [
        "AssignmentOutput",
        "EvaluationOutput",
        "RelationOutput",
        "SummaryOutput",
    ]


async def test_안건_요약을_켜면_요약을_한_번에_만들지_않고_안건마다_해석한다() -> None:
    gateway = MeetingGateway()
    await analyze_meeting(
        CASE,
        frozenset({AnalysisRegion.RELATIONS, AnalysisRegion.SUMMARY}),
        policies=POLICIES,
        models=_models(gateway),
        prompts=PROMPTS,
        meeting=MeetingSettings(agenda_summary=True, summary_relations=False),
    )
    assert {"SummaryOutput", "ReadingOutput"} & set(gateway.formats) == {"ReadingOutput"}


async def test_요청한_영역만_결과로_낸다() -> None:
    outcomes = await analyze_meeting(
        CASE,
        frozenset({AnalysisRegion.EVALUATION}),
        policies=POLICIES,
        models=_models(MeetingGateway()),
        prompts=PROMPTS,
        meeting=MEETING,
    )
    assert [region for region, _ in outcomes] == [AnalysisRegion.EVALUATION]


async def test_재생은_게이트웨이로_안_나간다(tmp_path: Path) -> None:
    cassette = FileCassette(tmp_path)
    recorded = _cassette_models(Mode.RECORD, cassette, MeetingGateway())
    await analyze_meeting(
        CASE, ALL, policies=POLICIES, models=recorded, prompts=PROMPTS, meeting=MEETING
    )
    gateway = MeetingGateway()
    replayed = _cassette_models(Mode.REPLAY, cassette, gateway)
    await analyze_meeting(
        CASE, ALL, policies=POLICIES, models=replayed, prompts=PROMPTS, meeting=MEETING
    )
    assert gateway.formats == []


async def test_재생은_녹음과_같은_영역_결과를_낸다(tmp_path: Path) -> None:
    cassette = FileCassette(tmp_path)
    recorded = _cassette_models(Mode.RECORD, cassette, MeetingGateway())
    first = await analyze_meeting(
        CASE, ALL, policies=POLICIES, models=recorded, prompts=PROMPTS, meeting=MEETING
    )
    replayed = _cassette_models(Mode.REPLAY, cassette, None)
    second = await analyze_meeting(
        CASE, ALL, policies=POLICIES, models=replayed, prompts=PROMPTS, meeting=MEETING
    )
    assert [(region, _result_of(outcome)) for region, outcome in second] == [
        (region, _result_of(outcome)) for region, outcome in first
    ]


async def test_녹음이_없으면_재생한_영역이_실패로_남는다(tmp_path: Path) -> None:
    replayed = _cassette_models(Mode.REPLAY, FileCassette(tmp_path), None)
    outcomes = await analyze_meeting(
        CASE,
        frozenset({AnalysisRegion.EVALUATION}),
        policies=POLICIES,
        models=replayed,
        prompts=PROMPTS,
        meeting=MEETING,
    )
    assert isinstance(outcomes[0][1], RegionFailure)


def _result_of(outcome: object) -> object:
    """결과 버전은 실행마다 새로 매겨 비교에서 뺍니다."""
    return getattr(outcome, "result", outcome)
