import json
from dataclasses import replace
from typing import Any

from heymoa.application.dto.meeting_analysis.input import ProposalReference
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    MeetingRelation,
    RegionSuccess,
    RelationResult,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind, RelationJudgment
from heymoa.infrastructure.persistence.meeting_archive import (
    archive_region,
    decode_region,
    encode_region,
)
from heymoa.infrastructure.server.schemas.meeting_relation import MeetingRelationBody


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
