import json

import pytest

from heymoa.application.dto.agendas import SettleProposalDto
from heymoa.application.identifiers.tsid import new_tsid
from heymoa.application.services.live_link.relation_request import build_relate_request
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.relation_lifecycle import RelationEdgeVo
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
    questions = json.loads(render_relate_request(request))["questions"][kind.lower()]
    labels = ("P1", "P2") if reverse else ("P2", "P1")
    number = next(q["number"] for q in questions if (q["s"], q["t"]) == labels)
    output = RelateChecks(
        valid=[number],
        invalid=[str(n) for n in range(1, len(request.candidates) + 1) if str(n) != number],
        insufficient=[],
    )
    answer = project_checks(request, output)
    start, end = (target, source) if reverse else (source, target)
    assert answer is not None and (answer.edges, answer.unavailable) == (
        (RelationEdgeVo(str(start.id), str(end.id), kind),),
        frozenset(),
    )
