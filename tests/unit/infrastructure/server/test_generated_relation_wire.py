from unittest.mock import Mock

import pytest

from heymoa.application.dto.meeting_analysis.input import ProposalReferenceDto
from heymoa.application.dto.meeting_analysis.meeting_links import MeetingLinkDto
from heymoa.application.dto.meeting_analysis.relation_pairs import RelationCallResultDto
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    RegionSuccessDto,
)
from heymoa.application.dto.project_analysis.input import ApprovedReferenceDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.meeting_analysis import MeetingReadiness
from heymoa.application.services.meeting_analysis.meeting_generation_service import (
    AgendaRoute,
    MeetingGenerationService,
    ModelRoute,
)
from heymoa.domain.value_objects.relations.meeting_link import LinkFate
from heymoa.infrastructure.persistence.runs.meeting_archive import archive_region
from heymoa.infrastructure.server.schemas.meeting.result_archive import parse_archived_result


@pytest.mark.parametrize("where", ["current", "prior", "approved"])
@pytest.mark.parametrize(
    "fate",
    [
        LinkFate.CONFLICTS_WITH,
        LinkFate.SUPERSEDES,
        LinkFate.CANCELS,
        LinkFate.RESOLVES,
        LinkFate.SUCCEEDS,
    ],
)
def test_생성한_강한_관계와_이어짐을_보관한_뒤_서버의_서로_다른_칸으로_보냅니다(
    where: str,
    fate: LinkFate,
) -> None:
    target = (
        ApprovedReferenceDto(Tsid(2), 3)
        if where == "approved"
        else ProposalReferenceDto(Tsid(2), 3)
    )
    note_id = None if where == "approved" else Tsid(10 if where == "current" else 9)
    link = MeetingLinkDto(
        ProposalReferenceDto(Tsid(1), 1), note_id, target, fate, (3,), "판정 근거"
    )
    service = MeetingGenerationService(
        Mock(spec=MeetingReadiness),
        result_version_factory=lambda: Tsid(20),
        models=Mock(spec=ModelRoute),
        agendas=Mock(spec=AgendaRoute),
    )
    outcome = service.with_links(
        RegionSuccessDto(Tsid(20), RelationCallResultDto()),
        RelationCallResultDto((link,), 1, 0, 1),
    )
    wire = parse_archived_result(archive_region(AnalysisRegion.RELATIONS, outcome)).model_dump(
        mode="json"
    )
    slot = "meetingLinks" if fate is LinkFate.SUCCEEDS else "conflicts"
    other = "conflicts" if slot == "meetingLinks" else "meetingLinks"
    expected_target = (
        {"type": "APPROVED", "itemId": str(Tsid(2)), "revision": 3}
        if where == "approved"
        else {"noteId": str(note_id), "proposalId": str(Tsid(2)), "revision": 3}
    )

    assert (wire[slot], wire.get(other, [])) == (
        [
            {
                "source": {"proposalId": str(Tsid(1)), "revision": 1},
                "target": expected_target,
                "kind": fate.value,
                "evidenceSequences": [3],
                "reason": "판정 근거",
            }
        ],
        [],
    )
