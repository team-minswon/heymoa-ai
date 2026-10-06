"""회의 뒤 분석 자리가 실행기에 등록되고 기록 줄에 영역별 결과를 싣는지 봅니다."""

import httpx

from benchmarks.cassette.registry import CassetteRegistry
from benchmarks.experiment.adapters import ADAPTERS, CASE_LOADERS
from benchmarks.experiment.definition import Workflow
from benchmarks.experiment.recording import Row
from benchmarks.experiment.workflows.port import RunContext
from benchmarks.settings import DEFAULT_SETTINGS, load_settings
from heymoa.infrastructure.policies.loading import load_policies
from tests.paths import DATASETS
from tests.unit.benchmarks.meeting.gateway import MeetingGateway

DATASET = "synthetic-meeting-proposal-cases-22"


def _run(transport: httpx.AsyncBaseTransport) -> RunContext:
    models = CassetteRegistry(
        "benchmark",
        "http://gateway.benchmark/v1",
        timeout_seconds=5.0,
        providers=("openai",),
        client=httpx.AsyncClient(transport=transport),
    )
    return RunContext(
        "meeting-probe", "baseline", load_policies(), models, load_settings(DEFAULT_SETTINGS)
    )


async def _first_row(workflow: Workflow, transport: httpx.AsyncBaseTransport) -> Row:
    loaded = CASE_LOADERS[workflow](DATASET, DATASETS)
    first = type(loaded)(loaded.origin, loaded.cases[:1])
    return await anext(ADAPTERS[workflow].rows(first, _run(transport)))


def test_회의_자리는_데이터셋_샘플에서_케이스를_읽는다() -> None:
    loaded = CASE_LOADERS[Workflow.MEETING_RELATION]("synthetic-meeting-smoke-cases-6", DATASETS)
    assert len(loaded.cases) == 6


async def test_회의_요약_자리는_관계와_요약_영역을_싣는다() -> None:
    row = await _first_row(Workflow.MEETING_SUMMARY, MeetingGateway())
    assert list(row["regions"]) == ["RELATIONS", "SUMMARY"]


async def test_관계_결과는_JSON_값으로_싣는다() -> None:
    row = await _first_row(Workflow.MEETING_RELATION, MeetingGateway())
    assert row["regions"]["RELATIONS"]["result"]["project_relations"] == []
