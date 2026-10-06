"""프로젝트 두 자리가 카세트를 지나 제품 경로로 돌고 기록 한 줄을 내는지 봅니다.

게이트웨이는 구조화 출력 하나를 답하는 대역입니다. 녹음한 뒤 게이트웨이 없이 재생해 같은 줄이 나오는지,
녹음이 없으면 그 케이스만 실패로 남는지, 기록 줄을 규칙 층이 그대로 읽는지를 봅니다.
"""

from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx

from benchmarks.budget.meter import Meter
from benchmarks.cassette.registry import CassetteRegistry
from benchmarks.cassette.store import FileCassette, Mode
from benchmarks.cassette.transport import build_cassette_transport
from benchmarks.experiment.adapters import ADAPTERS, CASE_LOADERS
from benchmarks.experiment.definition import Workflow
from benchmarks.experiment.recording import Row
from benchmarks.experiment.workflows.port import CaseSet, RunContext
from benchmarks.grading.rule_checks import Verdict
from benchmarks.project.relation_checks import check_relation_row
from benchmarks.settings import DEFAULT_SETTINGS, load_settings
from heymoa.domain.value_objects.project_relation import ProjectRelationKind
from heymoa.infrastructure.policies.loading import load_policies
from tests.paths import DATASETS
from tests.unit.benchmarks.gateway import StructuredGateway

RELATIONS = CASE_LOADERS[Workflow.PROJECT_RELATION](
    "synthetic-meeting-project-relation-cases-26", DATASETS
)
SUMMARIES = CASE_LOADERS[Workflow.PROJECT_SUMMARY]("synthetic-project-summary-cases-24", DATASETS)

REPLACES = {
    **{kind.value.lower(): [] for kind in ProjectRelationKind},
    "replaces": [
        {
            "source": "D1",
            "target": 1,
            "judgment": "PROPOSED",
            "reason": "3만원 결정을 폐기하고 2만5천원으로 바꿨습니다",
            "conditions": None,
            "citations": [4],
        }
    ],
    "task_changes": [],
}


def _only(loaded: CaseSet[Any], case_id: str) -> CaseSet[Any]:
    return replace(loaded, cases=tuple(item for item in loaded.cases if item[0] == case_id))


async def _rows(
    workflow: Workflow,
    loaded: CaseSet[Any],
    mode: Mode,
    cassette: Path,
    gateway: httpx.AsyncBaseTransport | None,
) -> list[Row]:
    client = httpx.AsyncClient(
        transport=build_cassette_transport(
            mode, FileCassette(cassette), gateway, meter=Meter("bench", 1, budget=None)
        )
    )
    models = CassetteRegistry(
        "benchmark",
        "http://gateway.benchmark/v1",
        timeout_seconds=5.0,
        providers=("openai",),
        client=client,
    )
    run = RunContext("bench", "baseline", load_policies(), models, load_settings(DEFAULT_SETTINGS))
    try:
        return [row async for row in ADAPTERS[workflow].rows(loaded, run)]
    finally:
        await client.aclose()


async def _record_price(cassette: Path) -> Row:
    loaded = _only(RELATIONS, "01-orbit-price-replaces")
    gateway = StructuredGateway(REPLACES)
    return (await _rows(Workflow.PROJECT_RELATION, loaded, Mode.RECORD, cassette, gateway))[0]


async def test_관계_자리는_선별한_관계를_기록한다(tmp_path: Path) -> None:
    row = await _record_price(tmp_path)
    assert [relation["kind"] for relation in row["relations"]] == ["REPLACES"]


async def test_관계_재생은_녹음과_같은_줄을_낸다(tmp_path: Path) -> None:
    recorded = await _record_price(tmp_path)
    loaded = _only(RELATIONS, "01-orbit-price-replaces")
    replayed = await _rows(Workflow.PROJECT_RELATION, loaded, Mode.REPLAY, tmp_path, None)
    assert replayed == [recorded]


async def test_녹음이_없으면_그_케이스만_실패로_남는다(tmp_path: Path) -> None:
    loaded = _only(RELATIONS, "01-orbit-price-replaces")
    rows = await _rows(Workflow.PROJECT_RELATION, loaded, Mode.REPLAY, tmp_path, None)
    assert [row["ok"] for row in rows] == [False]


async def test_기록한_관계_줄을_규칙_층이_읽는다(tmp_path: Path) -> None:
    row = await _record_price(tmp_path)
    case = dict(RELATIONS.cases)["01-orbit-price-replaces"]
    assert Verdict.VIOLATION not in {check.verdict for check in check_relation_row(row, case)}


async def test_불완전한_스냅숏은_게이트웨이로_안_나간다(tmp_path: Path) -> None:
    gateway = StructuredGateway({})
    loaded = _only(SUMMARIES, "17-incomplete-empty")
    await _rows(Workflow.PROJECT_SUMMARY, loaded, Mode.RECORD, tmp_path, gateway)
    assert gateway.calls == 0


async def test_불완전한_스냅숏은_실패_코드를_기록한다(tmp_path: Path) -> None:
    loaded = _only(SUMMARIES, "17-incomplete-empty")
    rows = await _rows(Workflow.PROJECT_SUMMARY, loaded, Mode.REPLAY, tmp_path, None)
    assert rows[0]["failure"]["code"] == "NEW_SOURCE_REQUIRED"


async def test_요약_자리는_복원한_문장을_기록한다(tmp_path: Path) -> None:
    payload = {
        "statements": [
            {
                "section": "CONCEPTS",
                "title": "멱등 키",
                "explanation": "재시도는 같은 멱등 키로 중복 청구를 막습니다.",
                "sources": [{"type": "APPROVED", "number": 2, "revision": 1, "evidence": [2]}],
            }
        ],
        "criteria": "현재 승인본",
        "unavailable_reason": None,
    }
    loaded = _only(SUMMARIES, "05-kinds-payguard")
    gateway = StructuredGateway(payload)
    rows = await _rows(Workflow.PROJECT_SUMMARY, loaded, Mode.RECORD, tmp_path, gateway)
    assert rows[0]["summary"]["statements"][0]["sources"][0]["item"]["id"] == "0000000HQGPK0"
