import json

from heymoa.application.dto.meeting_analysis.input import ProposalReferenceDto
from heymoa.application.dto.meeting_analysis.result import (
    EVALUATION_RETIRED,
    SUMMARY_SHAPE_RETIRED,
    AnalysisRegion,
    RegionSuccessDto,
)
from heymoa.application.dto.meeting_analysis.summary import (
    AgendaSectionDto,
    SummaryResultDto,
    SummarySentenceDto,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.infrastructure.persistence.runs.meeting_archive import (
    archive_region,
    decode_region,
    encode_region,
)
from heymoa.infrastructure.server.schemas.meeting_relation import RelationReferenceBody
from heymoa.infrastructure.server.schemas.meeting_result_archive import parse_archived_result
from heymoa.infrastructure.server.schemas.meeting_results import (
    MeetingSummaryBody,
)


def test_버전_없는_기존_전송_본문도_그대로_재조회합니다() -> None:
    from heymoa.application.dto.meeting_analysis.run import ArchivedRegionDto

    body = (
        b'{"contexts":[],"relations":[{"kind":"OLD_RELATION","definitionVersion":1,"label":"old"}]}'
    )
    archived = ArchivedRegionDto(AnalysisRegion.RELATIONS, Tsid(500), body, None)
    assert decode_region(encode_region(archived)) == archived


def summary() -> SummaryResultDto:
    """안건 A(1) 안에 결정 D(2)·인사이트 N(3, 둘째 판)을 둔 요약입니다."""
    agenda, decision, insight = (
        ProposalReferenceDto(Tsid(1), 1),
        ProposalReferenceDto(Tsid(2), 1),
        ProposalReferenceDto(Tsid(3), 2),
    )
    section = AgendaSectionDto(
        1,
        "안건",
        agenda,
        (agenda, decision, insight),
        (SummarySentenceDto("근거를 살폈습니다.", (insight,)),),
        (SummarySentenceDto("결정했습니다.", (decision,)),),
        (),
    )
    return SummaryResultDto(
        "한 줄", (SummarySentenceDto("결정했습니다.", (decision,)),), (section,)
    )


def test_요약_보관은_같은_봉투이고_참조만_wire_모양으로_돌아옵니다() -> None:
    archived = archive_region(AnalysisRegion.SUMMARY, RegionSuccessDto(Tsid(500), summary()))
    assert archived.body is not None and json.loads(archived.body)["format_version"] == 1
    body = parse_archived_result(archived)
    assert isinstance(body, MeetingSummaryBody)
    section = body.sections[0]
    assert (
        body.headline,
        section.agenda,
        section.description[0].proposals[0].model_dump(by_alias=True),
    ) == (
        "한 줄",
        RelationReferenceBody(proposal_id=str(Tsid(1)), revision=1),
        {"proposalId": str(Tsid(3)), "revision": 2},
    )


def test_안건_묶음_모양의_옛_요약_보관본은_퇴역_실패로_읽습니다() -> None:
    from heymoa.application.dto.meeting_analysis.run import ArchivedRegionDto

    body = b'{"format_version":1,"clustering":{"clusters":[]},"headline":null,"lead":[],"paragraphs":[]}'
    stored = encode_region(ArchivedRegionDto(AnalysisRegion.SUMMARY, Tsid(500), body, None))
    assert decode_region(stored) == ArchivedRegionDto(
        AnalysisRegion.SUMMARY, None, None, SUMMARY_SHAPE_RETIRED
    )


def test_요약_왕복은_보관_본문을_바꾸지_않습니다() -> None:
    first = archive_region(AnalysisRegion.SUMMARY, RegionSuccessDto(Tsid(500), summary()))
    assert decode_region(encode_region(first)) == first


def test_옛_평가_성공_보관본은_퇴역_실패로_읽습니다() -> None:
    from heymoa.application.dto.meeting_analysis.run import ArchivedRegionDto

    body = b'{"format_version":1,"observations":[],"scope":"s","criteria":"c"}'
    stored = encode_region(ArchivedRegionDto(AnalysisRegion.EVALUATION, Tsid(9), body, None))
    assert decode_region(stored) == ArchivedRegionDto(
        AnalysisRegion.EVALUATION, None, None, EVALUATION_RETIRED
    )
