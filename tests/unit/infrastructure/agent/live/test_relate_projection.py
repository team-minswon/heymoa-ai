import json

import pytest

from heymoa.application.dto.agendas import SettleProposalDto
from heymoa.application.identifiers.tsid import new_tsid
from heymoa.application.services.live_link.relation_request import build_relate_request
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.relations.lifecycle import RelationEdgeVo
from heymoa.infrastructure.agent.live.link.relate_checks import (
    RelateChecks,
    project_checks,
    render_relate_request,
)
from heymoa.infrastructure.policies.loading import load_policies


@pytest.mark.parametrize(
    ("kind", "source_kind", "target_kind", "reverse"),
    [
        ("SUPPORTS", ProposalKind.INSIGHT, ProposalKind.DECISION, False),
        ("CHALLENGES", ProposalKind.ISSUE, ProposalKind.DECISION, False),
        ("EXPLAINS", ProposalKind.INSIGHT, ProposalKind.STATUS_REPORT, False),
        ("ADDRESSES", ProposalKind.INSIGHT, ProposalKind.QUESTION, False),
        ("IMPLEMENTS", ProposalKind.ACTION_ITEM, ProposalKind.DECISION, False),
        ("DETAILS", ProposalKind.DECISION, ProposalKind.DECISION, False),
        ("DETAILS", ProposalKind.DECISION, ProposalKind.DECISION, True),
        ("UPDATES", ProposalKind.STATUS_REPORT, ProposalKind.ACTION_ITEM, False),
    ],
)
def test_입력의_번호만_성립시켜도_일곱_관계의_종류와_양방향이_보존된다(
    kind: str, source_kind: ProposalKind, target_kind: ProposalKind, reverse: bool
) -> None:
    source = SettleProposalDto(new_tsid(), source_kind, "새 명제", (2,), "", "새 발화")
    target = SettleProposalDto(new_tsid(), target_kind, "기존 명제", (1,), "", "기존 발화")
    request = build_relate_request(
        [source], [target], {source.id: (target.id,)}, load_policies().relations
    )
    questions = [
        row
        for row in json.loads(render_relate_request(request))["candidates"]
        if row["field"] == kind.lower()
    ]
    labels = ("P1", "P2") if reverse else ("P2", "P1")
    number = next(q["number"] for q in questions if (q["s"]["id"], q["t"]["id"]) == labels)
    output = RelateChecks.model_validate(
        {
            "checks": [
                {
                    "number": str(n),
                    "basis": "도착 명제에 대한 검사를 마쳤습니다",
                    "verdict": "VALID" if str(n) == number else "INVALID",
                }
                for n in range(1, len(request.candidates) + 1)
            ]
        }
    )
    answer = project_checks(request, output)
    start, end = (target, source) if reverse else (source, target)
    assert answer is not None and (answer.edges, answer.unavailable) == (
        (RelationEdgeVo(str(start.id), str(end.id), kind),),
        frozenset(),
    )


def test_중복_발화는_한_참조를_공유해도_명제마다_원문을_복원할_수_있다() -> None:
    shared = "견적은 낮지만 일정은 늦습니다.\n공급사를 비교해 주세요."
    separate = "비교 자료를 확인했습니다."
    insight = SettleProposalDto(new_tsid(), ProposalKind.INSIGHT, "단가가 낮다", (1,), "", shared)
    decision = SettleProposalDto(new_tsid(), ProposalKind.DECISION, "공급사 비교", (2,), "", shared)
    other = SettleProposalDto(new_tsid(), ProposalKind.INSIGHT, "자료 확인", (3,), "", separate)
    request = build_relate_request(
        [decision],
        [insight, other],
        {decision.id: (insight.id, other.id)},
        load_policies().relations,
    )
    rendered = json.loads(render_relate_request(request))
    quotes = rendered["quotes"]
    assert (
        len(quotes),
        {quotes[row[side]["quote"]] for row in rendered["candidates"] for side in ("s", "t")},
    ) == (2, {shared, separate})
