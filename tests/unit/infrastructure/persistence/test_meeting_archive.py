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
    """이어 쓰는 안건(40) 안에 결정 D(2)·인사이트 N(3, 둘째 판)을 두고, 다루지 않은 새 안건 하나를 더합니다.

    결정 문장은 어느 안건에도 없는 명제 O(9)도 가리킵니다.
    """
    decision, insight, outside = (
        ProposalReferenceDto(Tsid(2), 1),
        ProposalReferenceDto(Tsid(3), 2),
        ProposalReferenceDto(Tsid(9), 1),
    )
    kept = AgendaSectionDto(
        1,
        Tsid(40),
        None,
        "안건",
        True,
        (decision, insight),
        (SummarySentenceDto("근거를 살폈습니다.", (insight,)),),
        (SummarySentenceDto("결정했습니다.", (decision,)),),
        (),
    )
    planned = AgendaSectionDto(2, None, "a2", "예산", False, (), (), (), (), "예산 상한을 정한다")
    return SummaryResultDto(
        "한 줄",
        (SummarySentenceDto("결정했습니다.", (decision, outside)),),
        (kept, planned),
        as_of_sequence=120,
    )


def _wire() -> MeetingSummaryBody:
    body = parse_archived_result(
        archive_region(AnalysisRegion.SUMMARY, RegionSuccessDto(Tsid(500), summary()))
    )
    assert isinstance(body, MeetingSummaryBody)
    return body


def test_요약_보관은_형식_버전_1_봉투입니다() -> None:
    archived = archive_region(AnalysisRegion.SUMMARY, RegionSuccessDto(Tsid(500), summary()))

    assert archived.body is not None and json.loads(archived.body)["format_version"] == 1


def test_보관한_요약의_문장_참조는_wire_모양으로_돌아옵니다() -> None:
    section = _wire().sections[0]

    assert section.description[0].proposals[0].model_dump(by_alias=True) == {
        "proposalId": str(Tsid(3)),
        "revision": 2,
    }


def test_보관한_안건은_순번과_members_없이_소속_명제_id_로_나갑니다() -> None:
    section = _wire().model_dump(by_alias=True, exclude_none=True)["sections"][0]

    assert section == {
        "agendaId": str(Tsid(40)),
        "ref": str(Tsid(40)),
        "title": "안건",
        "completed": True,
        "proposalIds": [str(Tsid(2)), str(Tsid(3))],
        "description": [
            {
                "text": "근거를 살폈습니다.",
                "proposals": [{"proposalId": str(Tsid(3)), "revision": 2}],
            }
        ],
        "conclusions": [
            {"text": "결정했습니다.", "proposals": [{"proposalId": str(Tsid(2)), "revision": 1}]}
        ],
        "openItems": [],
    }


def test_다루지_않은_새_안건은_임시_참조와_빈_소속으로_나갑니다() -> None:
    section = _wire().sections[1]

    assert (section.ref, section.agenda_id, section.proposal_ids) == ("a2", None, [])


def test_결정_문장의_안건_밖_명제도_보관에서_잃지_않습니다() -> None:
    decision = _wire().decisions[0]

    assert [p.proposal_id for p in decision.proposals] == [str(Tsid(2)), str(Tsid(9))]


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


def test_보관한_안건_한_줄_요약이_wire_로_나갑니다() -> None:
    assert (
        _wire().model_dump(mode="json", by_alias=True)["sections"][1]["summary"]
        == "예산 상한을 정한다"
    )


def test_이어_쓰는_안건은_id_를_임시_참조로도_실어_늦은_쓰기에_지워져도_이어진다() -> None:
    section = _wire().sections[0]

    assert (section.agenda_id, section.ref) == (str(Tsid(40)), str(Tsid(40)))
