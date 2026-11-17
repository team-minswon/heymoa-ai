from dataclasses import replace

import pytest
from tests.unit.infrastructure.agent.meeting_analysis.test_link_graph import (
    POLICY,
    Embedder,
    _with_prior,
)
from tests.unit.infrastructure.agent.meeting_analysis.test_meeting_model import Model, build

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.relations.meeting_link import LinkFate
from heymoa.infrastructure.agent.analysis.link_graph import LangGraphMeetingLinker


@pytest.mark.parametrize(
    ("kind", "updates", "expected"),
    [
        (ProposalKind.ISSUE, {}, LinkFate.SUCCEEDS),
        (ProposalKind.ISSUE, {"closed": "예"}, LinkFate.RESOLVES),
        (ProposalKind.DECISION, {"incompatible": "예"}, LinkFate.CONFLICTS_WITH),
        (ProposalKind.DECISION, {"incompatible": "예", "replaces": "예"}, LinkFate.SUPERSEDES),
        (ProposalKind.ACTION_ITEM, {"cancels": "예"}, LinkFate.CANCELS),
    ],
)
@pytest.mark.parametrize("embed_fails", [False, True])
async def test_실제_후보와_검증_그래프가_엄격한_관계와_이어짐을_복원합니다(
    structured_meeting: MeetingInputDto,
    kind: ProposalKind,
    updates: dict[str, str],
    expected: LinkFate,
    embed_fails: bool,
) -> None:
    source = next(p for p in structured_meeting.current_items if p.kind is ProposalKind.DECISION)
    inputs = _with_prior(replace(structured_meeting, proposals=(replace(source, resolves=None),)))
    (prior,) = inputs.prior_notes
    inputs = replace(
        inputs,
        prior_notes=(
            replace(
                prior,
                proposals=(replace(prior.proposals[0], kind=kind),),
            ),
        ),
    )
    candidate = "취소" if kind is ProposalKind.ACTION_ITEM else "이어짐"
    model = Model(
        {"items": [{"p": "P1", "c": "C1", "fate": candidate, "reason": "후보 근거"}]},
        replies={
            "RelationPairOutput": {
                "answers": [
                    {
                        "h": "H1",
                        "same_target": "예",
                        "team_decided": "예",
                        "incompatible": "아니오",
                        "replaces": "아니오",
                        "cancels": "아니오",
                        "closed": "아니오",
                        "continues": "예",
                        "reason": "검증 근거",
                        **updates,
                    }
                ]
            }
        },
    )
    stages: list[str] = []
    linker = LangGraphMeetingLinker(
        build(model).links, Embedder(fails=embed_fails), POLICY, 4, stages.append
    )
    result = await linker.analyze_meetings(inputs, Tsid(1))

    assert (
        tuple((link.source, link.target, link.fate) for link in result.links),
        model.invocations,
        stages,
    ) == (
        ((source.reference, prior.proposals[0].reference, expected),),
        2,
        ["link_embedding"] if embed_fails else [],
    )


async def test_실제_그래프가_글자_불일치_의미_후보를_모델에_보냅니다(
    structured_meeting: MeetingInputDto,
) -> None:
    source = next(p for p in structured_meeting.current_items if p.kind is ProposalKind.DECISION)
    inputs = _with_prior(
        replace(structured_meeting, proposals=(replace(source, content="alpha", resolves=None),))
    )
    (prior,) = inputs.prior_notes
    inputs = replace(
        inputs,
        prior_notes=(replace(prior, proposals=(replace(prior.proposals[0], content="bravo"),)),),
    )
    model = Model(
        {"items": [{"p": "P1", "c": "없음", "fate": "새항목", "reason": "관련이 없습니다."}]}
    )
    linker = LangGraphMeetingLinker(build(model).links, Embedder(), POLICY, 4)
    result = await linker.analyze_meetings(inputs, Tsid(1))

    assert (result.links, model.invocations) == ((), 1)
