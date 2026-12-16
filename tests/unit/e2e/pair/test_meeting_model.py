"""짝 검사의 모델 대역을 실제 SDK와 회의 뒤 그래프로 읽습니다. 실서버 왕복 검사는 별도입니다."""

import importlib.util
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from benchmarks.meeting.run import analyze_meeting
from heymoa.application.dto.meeting_analysis.input import ProposalReferenceDto
from heymoa.application.dto.meeting_analysis.meeting_links import (
    PriorAgendaDto,
    PriorEvidenceDto,
    PriorNoteDto,
    PriorProposalDto,
)
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion, RegionSuccessDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.proposals.proposal import ProposalKind, ProposalStatus
from heymoa.domain.value_objects.relations.meeting_link import LinkFate
from heymoa.infrastructure.llm.embeddings import GatewayTextEmbedder, build_embeddings
from heymoa.infrastructure.llm.registry import ModelRegistry
from tests.paths import ROOT
from tests.unit.benchmarks.meeting.test_run import CASE, POLICIES, PROMPTS


@pytest.fixture
def gateway(monkeypatch: pytest.MonkeyPatch) -> Any:
    folder = ROOT / "infra/fake-model"
    monkeypatch.syspath_prepend(str(folder))
    spec = importlib.util.spec_from_file_location("pair_model", folder / "app.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.app


async def _analyze(gateway: Any, case: Any) -> dict[AnalysisRegion, Any]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway)) as client:
        models = ModelRegistry(
            "test",
            "http://pair.test/v1",
            timeout_seconds=5,
            providers=("openai",),
            http_client=client,
        )
        embedder = GatewayTextEmbedder(
            build_embeddings(
                POLICIES.gateway.embedding,
                "test",
                "http://pair.test/v1",
                ("openai",),
                http_async_client=client,
            )
        )
        return dict(
            await analyze_meeting(
                case,
                frozenset({AnalysisRegion.SUMMARY, AnalysisRegion.RELATIONS}),
                policies=POLICIES,
                models=models,
                prompts=PROMPTS,
                embedder=embedder,
            )
        )


async def test_새_짝_대역의_요약_본문이_대체_없이_제품_그래프를_통과합니다(gateway: Any) -> None:
    outcomes = await _analyze(gateway, CASE)
    summary = outcomes[AnalysisRegion.SUMMARY]
    assert isinstance(summary, RegionSuccessDto)
    assert (
        summary.result.headline,
        summary.result.abstract,
        summary.result.sections[0].summary,
    ) == (
        "짝 확인용 회의 제목",
        "짝 확인용 회의 정리입니다.",
        "짝 확인용 안건 핵심입니다.",
    )


def _with_prior() -> Any:
    decision = next(p for p in CASE.inputs.proposals if p.kind is ProposalKind.DECISION)
    prior = PriorNoteDto(
        Tsid(7),
        datetime(2026, 1, 1, tzinfo=UTC),
        (),
        (PriorAgendaDto(Tsid(9), "앞선 배포 안건", False, (Tsid(8),), (), (), ()),),
        (
            PriorProposalDto(
                ProposalReferenceDto(Tsid(8), 1),
                ProposalKind.DECISION,
                decision.content,
                ProposalStatus.OPEN,
                (PriorEvidenceDto(1, None, "앞선 배포 결정을 정했습니다."),),
            ),
        ),
    )
    return replace(CASE, inputs=replace(CASE.inputs, prior_notes=(prior,)))


async def test_새_짝_대역의_후보와_검증이_강한_관계와_이어짐을_만듭니다(gateway: Any) -> None:
    outcomes = await _analyze(gateway, _with_prior())
    relations = outcomes[AnalysisRegion.RELATIONS]
    assert isinstance(relations, RegionSuccessDto)
    assert (
        [(link.target_note_id, link.fate) for link in relations.result.conflicts],
        [link.fate for link in relations.result.meeting_links],
    ) == ([(Tsid(7), LinkFate.CONFLICTS_WITH)], [LinkFate.SUCCEEDS])


async def test_새_짝_대역의_안건_이어짐이_SUMMARY에_붙습니다(gateway: Any) -> None:
    outcomes = await _analyze(gateway, _with_prior())
    summary = outcomes[AnalysisRegion.SUMMARY]
    assert isinstance(summary, RegionSuccessDto)
    assert [
        (link.target_note_id, link.target_agenda_id) for link in summary.result.agenda_links
    ] == [(Tsid(7), Tsid(9))]
