import json
from dataclasses import replace
from hashlib import sha256
from typing import Any

import pytest

from heymoa.application.dto.meeting_analysis.input import ProposalReference
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    ContextAddition,
    EvaluationAxis,
    EvaluationObservation,
    EvaluationResult,
    MeetingRelation,
    RegionSuccess,
    RelationResult,
)
from heymoa.application.dto.meeting_analysis.review import ReviewReference
from heymoa.application.dto.meeting_analysis.summary import (
    ClusterMember,
    ClusterSentence,
    ClusterSet,
    ClusterSignals,
    DecisionSlot,
    MeetingCluster,
    ParagraphSlots,
    RelationKey,
    SummaryParagraph,
    SummaryResult,
    SummarySentence,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind, RelationJudgment
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.persistence.meeting_archive import (
    archive_region,
    decode_region,
    encode_region,
)
from heymoa.infrastructure.server.schemas.meeting_relation import (
    MeetingRelationBody,
    RelationReferenceBody,
    ReviewReferenceBody,
)
from heymoa.infrastructure.server.schemas.meeting_result_archive import parse_archived_result
from heymoa.infrastructure.server.schemas.meeting_results import (
    MeetingSummaryBody,
)


def relation() -> MeetingRelation:
    return MeetingRelation(
        ProposalReference(Tsid(2), 1),
        ProposalReference(Tsid(3), 1),
        MeetingRelationKind.EXECUTES,
        RelationJudgment.PROPOSED,
        "결정의 실행입니다.",
        (Tsid(101),),
    )


def test_정의가_변경돼도_생성_당시의_관계_정보를_보관합니다(monkeypatch: Any) -> None:
    result = relation()
    changed = replace(result.kind.definition, label="변경한 이름", version=2)
    monkeypatch.setattr(MeetingRelationKind, "definition", property(lambda _: changed))
    archived = archive_region(
        AnalysisRegion.RELATIONS, RegionSuccess(Tsid(500), RelationResult((), (result,)))
    )
    assert archived.body is not None
    stored = json.loads(archived.body)
    assert (
        stored["format_version"],
        stored["relations"][0]["label"],
        stored["relations"][0]["definition_version"],
    ) == (1, "실행으로 구체화", 1)


def test_서버_전송_변환이_실패해도_내부_보관은_영향받지_않습니다(monkeypatch: Any) -> None:
    def fail(*args: Any) -> None:
        raise RuntimeError("wire changed")

    monkeypatch.setattr(MeetingRelationBody, "of", fail)
    archived = archive_region(
        AnalysisRegion.RELATIONS, RegionSuccess(Tsid(500), RelationResult((), (relation(),)))
    )
    assert archived.body is not None and json.loads(archived.body)["relations"][0]["source"] == {
        "id": str(Tsid(2)),
        "revision": 1,
    }


def test_버전_없는_기존_전송_본문도_그대로_재조회합니다() -> None:
    from heymoa.application.dto.meeting_analysis.run import ArchivedRegion

    body = (
        b'{"contexts":[],"relations":[{"kind":"OLD_RELATION","definitionVersion":1,"label":"old"}]}'
    )
    archived = ArchivedRegion(AnalysisRegion.RELATIONS, Tsid(500), body, None)
    assert decode_region(encode_region(archived)) == archived


def summary() -> SummaryResult:
    """안건 A(1) 뿌리에 결정 D(2)·인사이트 N(3), 검토 참조 하나를 also 로 가진 요약입니다."""
    agenda, decision, insight = (
        ProposalReference(Tsid(1), 1),
        ProposalReference(Tsid(2), 1),
        ReviewReference(Tsid(3), 2),
    )
    supports = RelationKey(insight, decision, MeetingRelationKind.SUPPORTS_DECISION)
    cluster = MeetingCluster(
        1,
        agenda,
        (
            ClusterMember(decision, ProposalKind.DECISION, False),
            ClusterMember(insight, ProposalKind.INSIGHT, True),
        ),
        (supports,),
        (),
        ClusterSignals(2, 1, 0, 4),
        agenda,
    )
    paragraph = SummaryParagraph(
        1,
        "안건",
        ParagraphSlots((DecisionSlot(decision, (insight,)),), (), (), ()),
        (SummarySentence("결정했습니다.", (decision,), (supports,)),),
        (),
    )
    return SummaryResult(
        ClusterSet((cluster,)),
        ClusterSentence("한 줄", (1,)),
        (ClusterSentence("회의 전체.", (1,)),),
        (paragraph,),
    )


def test_요약_보관은_같은_봉투이고_참조만_wire_모양으로_돌아옵니다() -> None:
    archived = archive_region(AnalysisRegion.SUMMARY, RegionSuccess(Tsid(500), summary()))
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
        ReviewReferenceBody(type="REVIEW", item_id=str(Tsid(3)), revision=2),
        "SUPPORTS_DECISION",
        {"type": "REVIEW", "itemId": str(Tsid(3)), "revision": 2},
    )


def test_요약_왕복은_보관_본문을_바꾸지_않습니다() -> None:
    first = archive_region(AnalysisRegion.SUMMARY, RegionSuccess(Tsid(500), summary()))
    assert decode_region(encode_region(first)) == first


@pytest.mark.parametrize(
    ("region", "result", "digest"),
    [
        (
            AnalysisRegion.RELATIONS,
            RelationResult(
                (
                    ContextAddition(
                        ProposalReference(Tsid(1), 2),
                        "맥락",
                        (Tsid(31),),
                        RelationJudgment.PROPOSED,
                    ),
                ),
                (
                    MeetingRelation(
                        ProposalReference(Tsid(1), 2),
                        ProposalReference(Tsid(4), 1),
                        MeetingRelationKind.EXECUTES,
                        RelationJudgment.UNCERTAIN,
                        "이유",
                        (),
                    ),
                ),
            ),
            "20fde3313fe721be80f4fa7fc89df94d4a762a46fd385cf96c16cac21f8b1f62",
        ),
        (
            AnalysisRegion.EVALUATION,
            EvaluationResult(
                (
                    EvaluationObservation(
                        EvaluationAxis.DECISION_CLARITY,
                        "관찰",
                        "제안",
                        (ReviewReference(Tsid(3), 1),),
                        (Tsid(31),),
                    ),
                ),
                "범위",
                "기준",
                None,
            ),
            "3293932a51941ea3739ffc4f544dfbcdfd5135cf4fecaf9387c9d4cc74004132",
        ),
    ],
    ids=["RELATIONS", "EVALUATION"],
)
def test_기존_두_영역의_보관_본문은_바이트_단위로_같습니다(
    region: AnalysisRegion, result: Any, digest: str
) -> None:
    """요약 영역을 더하기 전(pro-34 `14748935`)의 같은 입력에서 잰 digest 입니다."""
    archived = archive_region(region, RegionSuccess(Tsid(9), result))
    assert archived.body is not None and sha256(archived.body).hexdigest() == digest
