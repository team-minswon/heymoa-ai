import json
from typing import Any

import pytest

from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.services.meeting_references import screen_relations
from heymoa.infrastructure.agent.analysis.outputs.meeting import RelationOutput
from heymoa.infrastructure.server.schemas.meeting_relation import MeetingRelationBody


def proof_payload() -> dict[str, Any]:
    """구조화 회의(안건 A1·결정 D1·할 일 T1·현황 S1·인사이트 N1)의 관계 넷입니다."""

    def item(citations: list[int], reason: str, **slots: Any) -> dict[str, Any]:
        return {"judgment": "PROPOSED", "reason": reason, "citations": citations, **slots}

    return {
        "contexts": [],
        "executes": [
            item(
                [1], "캐시 도입 결정을 적용 작업으로 구체화합니다.", decision="D1", action_item="T1"
            )
        ],
        "background": [],
        "resolves": [],
        "explains": [],
        "responds_to": [],
        "belongs_to": [
            item([1, 5], "캐시 도입 결정은 조회 성능 안건에 속합니다.", member="D1", agenda="A1")
        ],
        "reports_progress": [
            item(
                [6],
                "적용은 보고됐지만 성능 효과는 아직 미확인입니다.",
                status_report="S1",
                target="T1",
            )
        ],
        "supports_decision": [
            item(
                [7],
                "반복 조회 병목 관찰이 캐시 도입 판단의 근거입니다.",
                insight="N1",
                decision="D1",
            )
        ],
    }


def test_합성_회의의_연결을_같은_형식으로_전달합니다(structured_meeting: MeetingInput) -> None:
    result = screen_relations(
        structured_meeting, RelationOutput.model_validate(proof_payload()).to_drafts()
    ).result
    bodies = [MeetingRelationBody.of(item) for item in result.relations]
    print(
        json.dumps([body.model_dump(mode="json") for body in bodies], ensure_ascii=False, indent=2)
    )
    assert [(body.kind, body.label, body.definition_version) for body in bodies] == [
        ("EXECUTES", "실행으로 구체화", 1),
        ("BELONGS_TO", "안건 소속", 1),
        ("REPORTS_PROGRESS", "진행 보고", 1),
        ("SUPPORTS_DECISION", "판단 근거", 1),
    ]


def test_미래_관계도_전달_스키마_변경_없이_보존합니다(structured_meeting: MeetingInput) -> None:
    result = screen_relations(
        structured_meeting, RelationOutput.model_validate(proof_payload()).to_drafts()
    ).result
    payload = MeetingRelationBody.of(result.relations[0]).model_dump(mode="json")
    payload.update(kind="FUTURE_RELATION", label="새 관계", definitionVersion=2)
    assert (
        MeetingRelationBody.model_validate_json(json.dumps(payload)).model_dump(mode="json")
        == payload
    )


def test_열린_전달_어휘가_AI의_생성_제약을_풀지는_않습니다() -> None:
    """출력은 등록된 종류의 목록뿐이라 새 종류의 목록은 받지 않습니다."""
    payload = {**proof_payload(), "future_relation": []}
    with pytest.raises(ValueError):
        RelationOutput.model_validate(payload)
