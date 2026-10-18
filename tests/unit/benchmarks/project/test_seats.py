"""프로젝트 관계 자리가 카세트를 지나 제품 경로로 돌고 기록 한 줄을 내는지 봅니다.

게이트웨이는 새 후보·조건 질문을 답하는 짝 검사 대역입니다. 녹음한 뒤 게이트웨이 없이 재생해 같은 줄이 나오는지,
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
from benchmarks.project.claims import project_relation_units
from benchmarks.project.relation_checks import check_relation_row
from benchmarks.project.subjects import project_relation_subjects
from benchmarks.settings import DEFAULT_SETTINGS, load_settings
from heymoa.infrastructure.policies.loading import load_policies
from tests.paths import DATASETS
from tests.unit.e2e.pair.test_meeting_model import gateway as gateway

RELATIONS = CASE_LOADERS[Workflow.PROJECT_RELATION](
    "synthetic-meeting-project-relation-cases-26", DATASETS
)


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


async def _record_price(cassette: Path, gateway: Any) -> Row:
    loaded = _only(RELATIONS, "01-orbit-price-replaces")
    return (
        await _rows(
            Workflow.PROJECT_RELATION,
            loaded,
            Mode.RECORD,
            cassette,
            httpx.ASGITransport(app=gateway),
        )
    )[0]


async def test_관계_자리는_현재_후보와_조건_검증의_관계를_기록한다(
    tmp_path: Path, gateway: Any
) -> None:
    row = await _record_price(tmp_path, gateway)
    assert (row["ok"], row["checked"], [link["fate"] for link in row["links"]]) == (
        True,
        1,
        ["CONFLICTS_WITH"],
    )


async def test_관계_재생은_녹음과_같은_줄을_낸다(tmp_path: Path, gateway: Any) -> None:
    recorded = await _record_price(tmp_path, gateway)
    loaded = _only(RELATIONS, "01-orbit-price-replaces")
    replayed = await _rows(Workflow.PROJECT_RELATION, loaded, Mode.REPLAY, tmp_path, None)
    assert replayed == [recorded]


async def test_녹음이_없으면_그_케이스만_실패로_남는다(tmp_path: Path) -> None:
    loaded = _only(RELATIONS, "01-orbit-price-replaces")
    rows = await _rows(Workflow.PROJECT_RELATION, loaded, Mode.REPLAY, tmp_path, None)
    assert [row["ok"] for row in rows] == [False]


async def test_새_관계에_옛_정답을_통과로_세지_않는다(tmp_path: Path, gateway: Any) -> None:
    row = await _record_price(tmp_path, gateway)
    case = dict(RELATIONS.cases)["01-orbit-price-replaces"]
    assert {check.verdict for check in check_relation_row(row, case)} == {Verdict.NOT_APPLIED}


async def test_새_관계를_옛_의미_판정에_보내지_않는다(tmp_path: Path, gateway: Any) -> None:
    row = await _record_price(tmp_path, gateway)
    case = dict(RELATIONS.cases)["01-orbit-price-replaces"]
    assert (project_relation_subjects(row, case), project_relation_units(row, case)) == ((), ())
