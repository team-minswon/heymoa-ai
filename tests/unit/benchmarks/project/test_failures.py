"""운영 그래프의 모델 실패가 실험 기록에서 성공으로 바뀌지 않는지 확인합니다."""

from dataclasses import replace
from typing import Any

import httpx
import pytest

from benchmarks.experiment.recording import Row
from benchmarks.experiment.workflows.port import CaseSet, RunContext
from benchmarks.experiment.workflows.project import ProjectRelationAdapter
from benchmarks.project.cases import RelationCase
from benchmarks.settings import DEFAULT_SETTINGS, load_settings
from heymoa.application.dto.meeting_analysis.input import ProposalReferenceDto
from heymoa.application.dto.meeting_analysis.project_relation import ProjectRelationSourceDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import load_policies
from tests.unit.benchmarks.project.test_seats import RELATIONS
from tests.unit.e2e.pair.test_meeting_model import gateway as gateway

PRICE = dict(RELATIONS.cases)["01-orbit-price-replaces"]


class FailingTransport(httpx.AsyncBaseTransport):
    def __init__(self, app: Any, stage: str) -> None:
        self.inner = httpx.ASGITransport(app=app)
        self.schema = b"LinkCandidateOutput" if stage == "candidate" else b"RelationPairOutput"

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if b"CASE_FAIL" in request.content and self.schema in request.content:
            raise httpx.ConnectError("고정 모델 연결 실패", request=request)
        return await self.inner.handle_async_request(request)

    async def aclose(self) -> None:
        await self.inner.aclose()


def _failing(case: RelationCase) -> RelationCase:
    meeting = case.inputs.meeting
    return replace(
        case,
        inputs=replace(
            case.inputs,
            meeting=replace(
                meeting,
                proposals=tuple(
                    replace(p, content=p.content + " CASE_FAIL") for p in meeting.proposals
                ),
            ),
        ),
    )


async def _rows(gateway: Any, cases: tuple[tuple[str, RelationCase], ...], stage: str) -> list[Row]:
    policies = load_policies()
    meeting = policies.meeting_analysis
    policies = replace(
        policies,
        meeting_analysis=meeting.model_copy(
            update={
                "retry": meeting.retry.model_copy(
                    update={"initial_backoff_seconds": 0, "max_backoff_seconds": 0}
                ),
                "meeting_links": meeting.meeting_links.model_copy(
                    update={"min_candidate_chunk": 1, "min_verify_batch": 1}
                ),
            }
        ),
    )
    async with httpx.AsyncClient(transport=FailingTransport(gateway, stage)) as client:
        models = ModelRegistry(
            "test",
            "http://gateway.test/v1",
            timeout_seconds=5,
            providers=("openai",),
            http_client=client,
        )
        run = RunContext("test", "baseline", policies, models, load_settings(DEFAULT_SETTINGS))
        return [row async for row in ProjectRelationAdapter().rows(CaseSet("samples", cases), run)]


@pytest.mark.parametrize("stage", ["candidate", "verify"])
async def test_모델_실패_케이스_뒤에도_다음_케이스의_관계를_기록합니다(
    gateway: Any, stage: str
) -> None:
    rows = await _rows(gateway, (("failed", _failing(PRICE)), ("healthy", PRICE)), stage)

    assert [(row["case_id"], row["ok"], row["failed"], len(row["links"])) for row in rows] == [
        ("failed", False, 1, 0),
        ("healthy", True, 0, 1),
    ]


@pytest.mark.parametrize(("stage", "completed"), [("candidate", 2), ("verify", 3)])
async def test_일부_묶음_실패도_실패로_기록하고_완료한_관계는_보존합니다(
    gateway: Any, stage: str, completed: int
) -> None:
    inputs = PRICE.inputs
    source = inputs.meeting.proposals[0]
    failed = replace(source, reference=ProposalReferenceDto(Tsid(99), 1), content="CASE_FAIL")
    case = replace(
        PRICE,
        inputs=replace(
            inputs,
            meeting=replace(inputs.meeting, proposals=(source, failed)),
            sources=(
                inputs.sources[0],
                ProjectRelationSourceDto(failed.reference, inputs.sources[0].candidates),
            ),
        ),
    )
    (row,) = await _rows(gateway, (("partial", case),), stage)

    assert (row["ok"], row["completed"], row["failed"], row["checked"], len(row["links"])) == (
        False,
        completed,
        1,
        1,
        1,
    )


async def test_승인_후보의_현재_개정판_참조를_기록에서_보존합니다(gateway: Any) -> None:
    original = PRICE.inputs.targets[0]
    target = replace(original, reference=replace(original.reference, revision=7))
    case = replace(
        PRICE,
        inputs=replace(
            PRICE.inputs,
            targets=(target,),
            sources=(replace(PRICE.inputs.sources[0], candidates=(target.reference,)),),
            relations=(),
        ),
    )
    (row,) = await _rows(gateway, (("current-reference", case),), "candidate")
    (link,) = row["links"]

    assert (link["target_note_id"], link["target"]) == (
        None,
        {"id": str(target.reference.id), "revision": 7, "category": "APPROVED"},
    )
