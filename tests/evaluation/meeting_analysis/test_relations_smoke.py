"""회의 관계 생성(RELATIONS 영역)이 실제 게이트웨이 모델을 지나는지 보는 smoke 입니다.

입력은 실시간 lane 이 실제로 만든 명제를 굳힌 fixture(`tests/fixtures/meeting_analysis/smoke/`)이고
회의 하나에 모델 호출 하나라 몇 초면 끝납니다. 여섯 회의를 실시간 lane 부터 다시 흘리는 실측은
분 단위라 마지막 확인으로만 씁니다. 이 경로는 병합 뒤 한 번도 실제 모델을 지난 적이 없어
출력 스키마가 400 으로 거절되는 것을 아무도 몰랐습니다(APP-579).

판정은 하한선입니다 — 스키마가 받아들여지고, 선별 뒤 관계가 하나 이상 남고, 안건이 있으면
안건 소속이 붙고, 버린 관계가 낸 관계의 절반을 넘지 않습니다.
"""

import json
from pathlib import Path

import pytest

from heymoa.application.dto.meeting_analysis.input import (
    AppliedRange,
    MeetingInput,
    MeetingProposal,
    MeetingSpeaker,
    MeetingUtterance,
    OriginalCitation,
    ProposalReference,
    SourceRead,
)
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion, RelationDrafts
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.services.meeting_references import RelationScreening, screen_relations
from heymoa.domain.value_objects.change import CitationRole
from heymoa.domain.value_objects.live_dispatch import ApplyStatus
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind
from heymoa.domain.value_objects.proposal import CloseReason, ProposalKind, ProposalStatus
from heymoa.infrastructure.agent.analysis.meeting import LangChainMeetingGenerator
from heymoa.infrastructure.config.settings import LlmSettings
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import load_policies
from tests.evaluation.execution import Once, require_api_key

CASE_DIR = Path(__file__).resolve().parents[2] / "fixtures/meeting_analysis/smoke"
CASES = tuple(sorted(CASE_DIR.glob("*.json")))
IDS = tuple(path.stem for path in CASES)

pytestmark = pytest.mark.parametrize("path", CASES, ids=IDS)


def load_input(path: Path) -> MeetingInput:
    raw = json.loads(path.read_text(encoding="utf-8"))
    utterances = tuple(
        MeetingUtterance(parse_tsid(u["id"]), u["sequence"], u["text"], u["speaker"])
        for u in raw["utterances"]
    )
    speakers = tuple(
        MeetingSpeaker(s, s) for s in dict.fromkeys(u["speaker"] for u in raw["utterances"])
    )
    revisions = {p["id"]: p["revision"] for p in raw["proposals"]}
    proposals = tuple(
        MeetingProposal(
            reference=ProposalReference(parse_tsid(p["id"]), p["revision"]),
            kind=ProposalKind(p["kind"]),
            content=p["content"],
            status=ProposalStatus(p["status"]),
            close_reason=CloseReason(p["closeReason"]) if p["closeReason"] else None,
            citations=tuple(
                OriginalCitation(parse_tsid(c["segmentId"]), CitationRole(c["role"]))
                for c in p["citations"]
            ),
            resolves=ProposalReference(parse_tsid(p["resolves"]), revisions[p["resolves"]])
            if p["resolves"]
            else None,
        )
        for p in raw["proposals"]
    )
    last = utterances[-1].sequence
    return MeetingInput(
        note_id=Tsid(1),
        project_id=Tsid(2),
        read=SourceRead(
            1,
            1,
            last,
            True,
            True,
            True,
            True,
            (AppliedRange(Tsid(3), 1, last, ApplyStatus.APPLIED),),
        ),
        proposals=proposals,
        utterances=utterances,
        speakers=speakers,
    )


@pytest.fixture(scope="session")
def relation_generator() -> LangChainMeetingGenerator:
    settings = LlmSettings()
    api_key = settings.api_key.get_secret_value()
    require_api_key(api_key)
    policies = load_policies()
    models = ModelRegistry(
        api_key,
        settings.base_url,
        timeout_seconds=policies.gateway.request_timeout_seconds,
        providers=policies.gateway.allowed_providers,
    )
    return LangChainMeetingGenerator(
        policies.meeting_analysis, models, StaticPrompts(policies.prompt_fallbacks)
    )


@pytest.fixture(scope="session")
def screen_once() -> Once[str, RelationScreening]:
    return Once()


async def _screened(
    path: Path, generator: LangChainMeetingGenerator, once: Once[str, RelationScreening]
) -> tuple[MeetingInput, RelationScreening]:
    inputs = load_input(path)

    async def run() -> RelationScreening:
        drafts = await generator.generate_region(inputs, AnalysisRegion.RELATIONS, Tsid(9))
        assert isinstance(drafts, RelationDrafts)
        return screen_relations(inputs, drafts)

    return inputs, await once.run(path.stem, run)


async def test_스키마가_받아들여지고_선별_뒤_관계가_남습니다(
    path: Path,
    relation_generator: LangChainMeetingGenerator,
    screen_once: Once[str, RelationScreening],
) -> None:
    _, screening = await _screened(path, relation_generator, screen_once)
    assert len(screening.result.relations) >= 1, screening.dropped


async def test_안건이_있으면_안건_소속이_붙습니다(
    path: Path,
    relation_generator: LangChainMeetingGenerator,
    screen_once: Once[str, RelationScreening],
) -> None:
    inputs, screening = await _screened(path, relation_generator, screen_once)
    if not any(p.kind is ProposalKind.AGENDA for p in inputs.proposals):
        pytest.skip("안건 명제가 없는 회의입니다")
    assert any(r.kind is MeetingRelationKind.BELONGS_TO for r in screening.result.relations)


async def test_버린_관계가_낸_관계의_절반을_넘지_않습니다(
    path: Path,
    relation_generator: LangChainMeetingGenerator,
    screen_once: Once[str, RelationScreening],
) -> None:
    _, screening = await _screened(path, relation_generator, screen_once)
    emitted = len(screening.result.relations) + len(screening.dropped)
    assert len(screening.dropped) * 2 <= emitted, [d.reason for d in screening.dropped]
