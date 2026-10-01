"""모델이 명제 라벨 뒤에 붙여 쓴 설명(`D1(결정): …`)을 출력 스키마가 걷어 내고 라벨만 넘기는지 봅니다."""

from collections.abc import Callable
from typing import Any

import pytest
from pydantic import BaseModel

from heymoa.infrastructure.agent.analysis.outputs.meeting import (
    ContextOutput,
    ExecutesOutput,
    ObservationOutput,
)
from heymoa.infrastructure.agent.analysis.outputs.project_relation import (
    ProjectLinkOutput,
    TaskChangeOutput,
)
from heymoa.infrastructure.agent.analysis.outputs.summary import SentenceOutput

_LINK = {"judgment": "PROPOSED", "reason": "근거", "citations": [1]}

_CASES: dict[str, tuple[type[BaseModel], Callable[[str], dict[str, Any]], Callable[[Any], str]]] = {
    "관계 끝점": (
        ExecutesOutput,
        lambda label: {**_LINK, "decision": label, "action_item": "T1"},
        lambda output: output.decision,
    ),
    "맥락 설명": (
        ContextOutput,
        lambda label: {
            "proposal": label,
            "explanation": "설명",
            "citations": [1],
            "judgment": "PROPOSED",
        },
        lambda output: output.proposal,
    ),
    "평가 관찰": (
        ObservationOutput,
        lambda label: {
            "axis": "DECISION_CLARITY",
            "observation": "관찰",
            "suggestion": "제안",
            "proposals": [label],
            "citations": [1],
        },
        lambda output: output.proposals[0],
    ),
    "요약 문장": (
        SentenceOutput,
        lambda label: {"text": "문장", "proposals": [label], "relations": []},
        lambda output: output.proposals[0],
    ),
    "프로젝트 관계": (
        ProjectLinkOutput,
        lambda label: {
            "source": label,
            "target": 1,
            "kind": "REFINES",
            "judgment": "PROPOSED",
            "reason": "근거",
            "conditions": None,
            "citations": [1],
        },
        lambda output: output.source,
    ),
    "할 일 변경": (
        TaskChangeOutput,
        lambda label: {
            "source": label,
            "target": 1,
            "assignee": None,
            "due": None,
            "reason": "근거",
            "citations": [1],
        },
        lambda output: output.source,
    ),
}


@pytest.mark.parametrize("label", ["D1(결정): 배터리 선택을 잠정안으로 구분", "[D1] 배터리", " D1"])
@pytest.mark.parametrize("where", list(_CASES))
def test_라벨_뒤에_붙은_설명은_걷어_내고_앞의_라벨만_넘깁니다(where: str, label: str) -> None:
    schema, payload, read = _CASES[where]
    assert read(schema.model_validate(payload(label))) == "D1"


@pytest.mark.parametrize("label", ["결정 D1", "1"])
def test_라벨로_시작하지_않는_글은_그대로_넘겨_선별이_거절하게_합니다(label: str) -> None:
    schema, payload, read = _CASES["관계 끝점"]
    assert read(schema.model_validate(payload(label))) == label
