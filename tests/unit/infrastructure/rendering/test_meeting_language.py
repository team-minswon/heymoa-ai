import json
import re
from dataclasses import replace
from datetime import UTC, datetime
from unittest.mock import Mock

import pytest

from heymoa.application.dto.agendas import SettleProposalDto
from heymoa.application.dto.meeting_analysis.meeting_links import (
    AgendaLinkHereDto,
    AgendaLinkInputDto,
    AgendaSketchDto,
    LinkCandidateInputDto,
    LinkEvidenceDto,
    LinkHypothesisDto,
    LinkVerifyInputDto,
)
from heymoa.application.dto.meeting_analysis.relation_pairs import RelationPairDto, RelationPairsDto
from heymoa.application.dto.project_analysis.input import ApprovedReferenceDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.live_link.relation_request import build_relate_request
from heymoa.domain.value_objects.language import Language
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.relations.meeting_link import LinkFate
from heymoa.infrastructure.agent.analysis.meeting_links import (
    render_agenda_link,
    render_link_candidates,
    render_link_verify,
)
from heymoa.infrastructure.agent.live.link.relate_call import LangChainRelationLinker
from heymoa.infrastructure.agent.live.link.relate_checks import render_relate_request
from heymoa.infrastructure.llm.prompts.source import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.rendering.meeting_relation_pairs import render_relation_pairs
from tests.unit.infrastructure.agent.meeting_analysis.test_meeting_model import Model
from tests.unit.infrastructure.agent.meeting_analysis.test_model_language import SOURCE, TARGET

PHRASES = load_policies(language=Language.EN).phrases


@pytest.mark.parametrize("origin", ["current", "past", "approved"])
def test_영어_관계_입력의_출처와_근거가_영어로_표시됩니다(origin: str) -> None:
    source = replace(SOURCE, evidence=(LinkEvidenceDto(2, "Alex", "Use Redis"),), candidates=(0,))
    target = replace(TARGET, evidence=(LinkEvidenceDto(1, "Sam", "Cache locally"),))
    if origin == "current":
        target = replace(target, note_id=Tsid(10))
    elif origin == "past":
        target = replace(target, started_at=datetime(2026, 10, 1, tzinfo=UTC))
    else:
        target = replace(target, note_id=None, reference=ApprovedReferenceDto(Tsid(2), 1))
    rendered = render_relation_pairs(
        RelationPairsDto(Tsid(10), (RelationPairDto(source, target, LinkFate.SUPERSEDES),)),
        labels=PHRASES,
    )
    candidates = render_link_candidates(LinkCandidateInputDto((source,), (target,)), labels=PHRASES)
    verified = render_link_verify(
        LinkVerifyInputDto((LinkHypothesisDto(source, target, LinkFate.SUPERSEDES),)),
        labels=PHRASES,
    )
    assert re.search("[가-힣]", rendered + candidates + verified) is None


def test_영어_안건의_날짜와_사슬과_결론을_표시합니다() -> None:
    sketch = AgendaSketchDto(
        "Cache",
        ("Use Redis",),
        ("Deploy Redis",),
        ("Who owns it?",),
        2,
        1,
        datetime(2026, 10, 1, tzinfo=UTC),
    )
    rendered = render_agenda_link(
        AgendaLinkInputDto((AgendaLinkHereDto(sketch, (1,)),), (sketch, sketch), ((0, 1),)),
        labels=PHRASES,
    )
    assert (
        "Meeting 2 · agenda 1" in rendered,
        "2026-10-01" in rendered,
        "A1 → A2" in rendered,
        re.search("[가-힣]", rendered),
    ) == (True, True, True, None)


@pytest.mark.parametrize(
    "kind, source_kind, target_kind",
    [
        ("supports", ProposalKind.INSIGHT, ProposalKind.DECISION),
        ("challenges", ProposalKind.ISSUE, ProposalKind.DECISION),
        ("explains", ProposalKind.INSIGHT, ProposalKind.STATUS_REPORT),
        ("addresses", ProposalKind.INSIGHT, ProposalKind.QUESTION),
        ("implements", ProposalKind.ACTION_ITEM, ProposalKind.DECISION),
        ("details", ProposalKind.DECISION, ProposalKind.DECISION),
        ("updates", ProposalKind.STATUS_REPORT, ProposalKind.ACTION_ITEM),
    ],
)
def test_실시간_일곱_관계의_검사_질문을_영어로_표시합니다(
    kind: str, source_kind: ProposalKind, target_kind: ProposalKind
) -> None:
    source = SettleProposalDto(
        Tsid(1), source_kind, "New evidence", (2,), "Alex", "Actual observation"
    )
    target = SettleProposalDto(
        Tsid(2), target_kind, "Earlier item", (1,), "Sam", "Earlier statement"
    )
    request = build_relate_request(
        [source], [target], {source.id: (target.id,)}, load_policies().relations
    )
    rendered = json.loads(render_relate_request(request, labels=PHRASES))
    questions = [row["check"] for row in rendered["candidates"] if row["field"] == kind]
    assert (bool(questions), re.search("[가-힣]", json.dumps(rendered, ensure_ascii=False))) == (
        True,
        None,
    )


async def test_실시간_linker가_주입한_영어_검사_질문을_모델에_보냅니다() -> None:
    policies = load_policies()
    source = SettleProposalDto(
        Tsid(1), ProposalKind.DECISION, "Select vendor", (2,), "Alex", "Approve vendor"
    )
    target = SettleProposalDto(
        Tsid(2), ProposalKind.INSIGHT, "Lower cost", (1,), "Sam", "Cost is lower"
    )
    request = build_relate_request(
        [source], [target], {source.id: (target.id,)}, policies.relations
    )
    model = Model(
        {
            "checks": [
                {"number": str(n), "basis": "Evidence", "verdict": "VALID"}
                for n in range(1, len(request.candidates) + 1)
            ]
        }
    )
    registry = Mock(spec=ModelRegistry)
    registry.chat_model.return_value = model
    linker = LangChainRelationLinker(
        policies.agendas.relation,
        1,
        registry,
        StaticPrompts({policies.agendas.relation.prompt: "Check the relations.\n{input}"}),
        labels=PHRASES,
    )
    result = await linker.link_relations(request, "run")
    assert (result is not None, re.search("[가-힣]", str(model.messages))) == (True, None)
