import json
from typing import Any

import pytest

from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.services.meeting_references import validate_relations
from heymoa.infrastructure.agent.analysis.meeting_output import RelationOutput
from heymoa.infrastructure.server.schemas.meeting_relation import MeetingRelationBody


def proof_payload() -> dict[str, Any]:
    links = [
        ("BELONGS_TO", 2, 8, [1, 5], "캐시 도입 결정은 조회 성능 안건에 속합니다."),
        ("SUPPORTS_DECISION", 10, 2, [7], "반복 조회 병목 관찰이 캐시 도입 판단의 근거입니다."),
        ("EXECUTES", 2, 3, [1], "캐시 도입 결정을 적용 작업으로 구체화합니다."),
        ("REPORTS_PROGRESS", 9, 3, [6], "적용은 보고됐지만 성능 효과는 아직 미확인입니다."),
    ]
    return {
        "contexts": [],
        "relations": [
            {
                "source": {"number": source, "revision": 1},
                "target": {"number": target, "revision": 1},
                "kind": kind,
                "judgment": "PROPOSED",
                "reason": reason,
                "citations": citations,
            }
            for kind, source, target, citations, reason in links
        ],
    }


def test_합성_회의의_연결을_같은_형식으로_전달합니다(structured_meeting: MeetingInput) -> None:
    result = validate_relations(
        structured_meeting,
        RelationOutput.model_validate(proof_payload()).to_result(structured_meeting),
    )
    bodies = [MeetingRelationBody.of(item) for item in result.relations]
    print(
        json.dumps([body.model_dump(mode="json") for body in bodies], ensure_ascii=False, indent=2)
    )
    assert [(body.kind, body.label, body.definition_version) for body in bodies] == [
        ("BELONGS_TO", "안건 소속", 1),
        ("SUPPORTS_DECISION", "판단 근거", 1),
        ("EXECUTES", "실행으로 구체화", 1),
        ("REPORTS_PROGRESS", "진행 보고", 1),
    ]


def test_미래_관계도_전달_스키마_변경_없이_보존합니다(structured_meeting: MeetingInput) -> None:
    result = RelationOutput.model_validate(proof_payload()).to_result(structured_meeting)
    payload = MeetingRelationBody.of(result.relations[0]).model_dump(mode="json")
    payload.update(kind="FUTURE_RELATION", label="새 관계", definitionVersion=2)
    assert (
        MeetingRelationBody.model_validate_json(json.dumps(payload)).model_dump(mode="json")
        == payload
    )


def test_열린_전달_어휘가_AI의_생성_제약을_풀지는_않습니다() -> None:
    payload = proof_payload()
    payload["relations"][0]["kind"] = "FUTURE_RELATION"
    with pytest.raises(ValueError):
        RelationOutput.model_validate(payload)
