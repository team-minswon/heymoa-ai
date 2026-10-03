import json
from dataclasses import replace
from hashlib import sha256
from typing import Any

import pytest

from heymoa.application.dto.meeting_analysis.input import ProposalReferenceDto
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    ContextAdditionDto,
    EvaluationAxis,
    EvaluationObservationDto,
    EvaluationResultDto,
    MeetingRelationDto,
    RegionSuccessDto,
    RelationResultDto,
)
from heymoa.application.dto.meeting_analysis.summary import (
    ClusterMemberDto,
    ClusterSentenceDto,
    ClusterSetDto,
    ClusterSignalsDto,
    DecisionSlotDto,
    MeetingClusterDto,
    ParagraphSlotsDto,
    RelationKeyDto,
    SummaryParagraphDto,
    SummaryResultDto,
    SummarySentenceDto,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind, RelationJudgment
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.persistence.runs.meeting_archive import (
    archive_region,
    decode_region,
    encode_region,
)
from heymoa.infrastructure.server.schemas.meeting_relation import (
    MeetingRelationBody,
    RelationReferenceBody,
)
from heymoa.infrastructure.server.schemas.meeting_result_archive import parse_archived_result
from heymoa.infrastructure.server.schemas.meeting_results import (
    MeetingSummaryBody,
)


def relation() -> MeetingRelationDto:
    return MeetingRelationDto(
        ProposalReferenceDto(Tsid(2), 1),
        ProposalReferenceDto(Tsid(3), 1),
        MeetingRelationKind.IMPLEMENTS,
        RelationJudgment.PROPOSED,
        "결정의 실행입니다.",
        (Tsid(101),),
        "결정 실행",
        1,
    )


def test_만든_당시의_관계_정의_이름과_버전을_보관합니다() -> None:
    result = replace(relation(), label="당시 이름", definition_version=2)
    archived = archive_region(
        AnalysisRegion.RELATIONS, RegionSuccessDto(Tsid(500), RelationResultDto((), (result,)))
    )
    assert archived.body is not None
    stored = json.loads(archived.body)
    assert (
        stored["format_version"],
        stored["relations"][0]["label"],
        stored["relations"][0]["definition_version"],
    ) == (1, "당시 이름", 2)


def test_서버_전송_변환이_실패해도_내부_보관은_영향받지_않습니다(monkeypatch: Any) -> None:
    def fail(*args: Any) -> None:
        raise RuntimeError("wire changed")

    monkeypatch.setattr(MeetingRelationBody, "of", fail)
    archived = archive_region(
        AnalysisRegion.RELATIONS, RegionSuccessDto(Tsid(500), RelationResultDto((), (relation(),)))
    )
    assert archived.body is not None and json.loads(archived.body)["relations"][0]["source"] == {
        "id": str(Tsid(2)),
        "revision": 1,
    }


def test_버전_없는_기존_전송_본문도_그대로_재조회합니다() -> None:
    from heymoa.application.dto.meeting_analysis.run import ArchivedRegionDto

    body = (
        b'{"contexts":[],"relations":[{"kind":"OLD_RELATION","definitionVersion":1,"label":"old"}]}'
    )
    archived = ArchivedRegionDto(AnalysisRegion.RELATIONS, Tsid(500), body, None)
    assert decode_region(encode_region(archived)) == archived


def summary() -> SummaryResultDto:
    """안건 A(1) 뿌리에 결정 D(2)·인사이트 N(3)을 둔 요약입니다."""
    agenda, decision, insight = (
        ProposalReferenceDto(Tsid(1), 1),
        ProposalReferenceDto(Tsid(2), 1),
        ProposalReferenceDto(Tsid(3), 2),
    )
    supports = RelationKeyDto(insight, decision, MeetingRelationKind.SUPPORTS)
    cluster = MeetingClusterDto(
        1,
        agenda,
        (
            ClusterMemberDto(decision, ProposalKind.DECISION, False),
            ClusterMemberDto(insight, ProposalKind.INSIGHT, True),
        ),
        (supports,),
        (),
        ClusterSignalsDto(2, 1, 0, 4),
        agenda,
    )
    paragraph = SummaryParagraphDto(
        1,
        "안건",
        ParagraphSlotsDto((DecisionSlotDto(decision, (insight,)),), (), (), ()),
        (SummarySentenceDto("결정했습니다.", (decision,), (supports,)),),
        (),
    )
    return SummaryResultDto(
        ClusterSetDto((cluster,)),
        ClusterSentenceDto("한 줄", (1,)),
        (ClusterSentenceDto("회의 전체.", (1,)),),
        (paragraph,),
    )


def test_요약_보관은_같은_봉투이고_참조만_wire_모양으로_돌아옵니다() -> None:
    archived = archive_region(AnalysisRegion.SUMMARY, RegionSuccessDto(Tsid(500), summary()))
    assert archived.body is not None and json.loads(archived.body)["format_version"] == 1
    body = parse_archived_result(archived)
    assert isinstance(body, MeetingSummaryBody)
    cluster = body.clusters[0]
    assert (
        cluster.agenda,
        cluster.members[1].proposal,
        cluster.relations[0].kind,
        body.paragraphs[0].slots.decisions[0].insights[0].model_dump(by_alias=True),
    ) == (
        RelationReferenceBody(proposal_id=str(Tsid(1)), revision=1),
        RelationReferenceBody(proposal_id=str(Tsid(3)), revision=2),
        "SUPPORTS",
        {"proposalId": str(Tsid(3)), "revision": 2},
    )


def test_요약_왕복은_보관_본문을_바꾸지_않습니다() -> None:
    first = archive_region(AnalysisRegion.SUMMARY, RegionSuccessDto(Tsid(500), summary()))
    assert decode_region(encode_region(first)) == first


@pytest.mark.parametrize(
    ("region", "result", "digest"),
    [
        (
            AnalysisRegion.RELATIONS,
            RelationResultDto(
                (
                    ContextAdditionDto(
                        ProposalReferenceDto(Tsid(1), 2),
                        "맥락",
                        (Tsid(31),),
                        RelationJudgment.PROPOSED,
                    ),
                ),
                (
                    MeetingRelationDto(
                        ProposalReferenceDto(Tsid(1), 2),
                        ProposalReferenceDto(Tsid(4), 1),
                        MeetingRelationKind.IMPLEMENTS,
                        RelationJudgment.UNCERTAIN,
                        "이유",
                        (),
                        "결정 실행",
                        1,
                    ),
                ),
            ),
            "0aff23642dba2496a9f075aeb74492c8c71fe27a9bad660b66b821c5f6a759b0",
        ),
        (
            AnalysisRegion.EVALUATION,
            EvaluationResultDto(
                (
                    EvaluationObservationDto(
                        EvaluationAxis.DECISION_CLARITY,
                        "관찰",
                        "제안",
                        (ProposalReferenceDto(Tsid(3), 1),),
                        (Tsid(31),),
                    ),
                ),
                "범위",
                "기준",
                None,
            ),
            "83df07460dedd06eba88759d3adade3b417a85ad9c5f197c6a022f1636c42786",
        ),
    ],
    ids=["RELATIONS", "EVALUATION"],
)
def test_기존_두_영역의_보관_본문은_바이트_단위로_같습니다(
    region: AnalysisRegion, result: Any, digest: str
) -> None:
    """요약 영역을 더하기 전(pro-34 `14748935`)의 같은 입력에서 잰 digest 입니다."""
    archived = archive_region(region, RegionSuccessDto(Tsid(9), result))
    assert archived.body is not None and sha256(archived.body).hexdigest() == digest
