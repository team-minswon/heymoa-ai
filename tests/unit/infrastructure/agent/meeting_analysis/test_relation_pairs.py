from datetime import UTC, datetime
from typing import Any
from unittest.mock import Mock

import pytest
from tests.unit.infrastructure.agent.meeting_analysis.test_meeting_model import Model

from heymoa.application.dto.meeting_analysis.input import ProposalReferenceDto
from heymoa.application.dto.meeting_analysis.meeting_links import (
    LinkCandidateProposalDto,
    LinkEvidenceDto,
    LinkHypothesisDto,
    LinkVerifyInputDto,
)
from heymoa.application.dto.meeting_analysis.relation_pairs import (
    RelationPairDto,
    RelationPairsDto,
    RelationTargetDto,
)
from heymoa.application.dto.project_analysis.input import ApprovedReferenceDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.relations.meeting_link import LinkFate
from heymoa.infrastructure.agent.analysis.meeting import build_meeting_models
from heymoa.infrastructure.agent.analysis.outputs.relation_pairs import relation_pair_output
from heymoa.infrastructure.llm.prompts.source import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.rendering.meeting_relation_pairs import render_relation_pairs
from heymoa.infrastructure.rendering.meeting_summary import SummaryPhrases


def answer(**changes: Any) -> dict[str, Any]:
    return {
        "h": "H1",
        "same_target": "예",
        "team_decided": "예",
        "incompatible": "아니오",
        "replaces": "아니오",
        "cancels": "아니오",
        "closed": "아니오",
        "continues": "예",
        "reason": "같은 문제의 일부만 다뤘습니다.",
        **changes,
    }


@pytest.mark.parametrize("kind", [ProposalKind.QUESTION, ProposalKind.ISSUE])
def test_일부만_다룬_답은_이어짐으로_옮깁니다(kind: ProposalKind) -> None:
    output = relation_pair_output(1).model_validate({"answers": [answer()]})
    (draft,) = output.to_drafts()

    assert LinkFate.from_answers(ProposalKind.DECISION, kind, draft.answers) is LinkFate.SUCCEEDS


def test_명시적으로_대체하지_않은_답은_바뀜으로_올리지_않습니다() -> None:
    output = relation_pair_output(1).model_validate({"answers": [answer(continues="아니오")]})
    (draft,) = output.to_drafts()

    assert (
        LinkFate.from_answers(ProposalKind.DECISION, ProposalKind.DECISION, draft.answers) is None
    )


@pytest.mark.parametrize("row", [answer(h="H2"), answer(continues="YES"), {"h": "H1"}])
def test_쌍_범위와_조건_답이_잘못되면_거절합니다(row: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        relation_pair_output(1).model_validate({"answers": [row]})


@pytest.mark.parametrize("where", ["current", "prior", "approved"])
def test_현재와_이전_회의와_승격_항목을_구별하고_근거를_보냅니다(where: str) -> None:
    source = LinkCandidateProposalDto(
        ProposalReferenceDto(Tsid(1), 1),
        ProposalKind.DECISION,
        "뒤 본문",
        (LinkEvidenceDto(20, "민수", "뒤 근거"),),
        (),
    )
    target = RelationTargetDto(
        None if where == "approved" else Tsid(10 if where == "current" else 9),
        ApprovedReferenceDto(Tsid(2), 3)
        if where == "approved"
        else ProposalReferenceDto(Tsid(2), 3),
        ProposalKind.DECISION,
        "앞 본문",
        (LinkEvidenceDto(5, "영희", "앞 근거"),),
        datetime(2026, 10, 1, tzinfo=UTC) if where == "prior" else None,
    )
    rendered = render_relation_pairs(RelationPairsDto(Tsid(10), (RelationPairDto(source, target),)))
    label = {
        "current": "[현재 회의의 앞 명제]",
        "prior": "[이전 회의 · 시작 2026-10-01]",
        "approved": "[프로젝트 승격 항목]",
    }[where]

    assert all(
        value in rendered
        for value in (label, "뒤 명제 [현재 회의]", "민수: 뒤 근거", "영희: 앞 근거")
    )


def test_승격_항목에_노트_참조를_섞지_않습니다() -> None:
    with pytest.raises(ValueError, match="노트 참조"):
        RelationTargetDto(
            Tsid(1), ApprovedReferenceDto(Tsid(2), 1), ProposalKind.DECISION, "본문", ()
        )


@pytest.mark.parametrize("call", ["judge", "verify"])
async def test_쌍_판정은_실제_호출에_medium과_새_출력_스키마를_사용합니다(call: str) -> None:
    policies = load_policies()
    registry = Mock(spec=ModelRegistry)
    model = Model({"answers": [answer()]})
    registry.chat_model.return_value = model
    generator = build_meeting_models(
        policies.meeting_analysis,
        registry,
        StaticPrompts(policies.prompt_fallbacks),
        summary=SummaryPhrases.from_phrases(policies.phrases, policies.language),
    )
    source = LinkCandidateProposalDto(
        ProposalReferenceDto(Tsid(1), 1),
        ProposalKind.DECISION,
        "뒤 본문",
        (),
        (),
    )
    target = RelationTargetDto(
        Tsid(10),
        ProposalReferenceDto(Tsid(2), 1),
        ProposalKind.ISSUE,
        "앞 본문",
        (),
    )
    if call == "judge":
        result = await generator.links.judge_pairs(
            RelationPairsDto(Tsid(10), (RelationPairDto(source, target),)),
            Tsid(9),
        )
    else:
        past = RelationTargetDto(
            Tsid(8),
            ProposalReferenceDto(Tsid(2), 1),
            ProposalKind.ISSUE,
            "앞 본문",
            (),
            datetime(2026, 10, 1, tzinfo=UTC),
        )
        result = await generator.links.verify_links(
            LinkVerifyInputDto((LinkHypothesisDto(source, past, LinkFate.RESOLVES),)),
            Tsid(9),
        )

    assert (
        registry.chat_model.call_args.args[0].effort,
        result[0].hypothesis,
        LinkFate.from_answers(source.kind, target.kind, result[0].answers),
    ) == ("medium", 0, LinkFate.SUCCEEDS)
