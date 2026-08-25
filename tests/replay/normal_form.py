"""내부 정규형과 wire 투영입니다. 이행 순서 1번.

설계 문서의 주장은 "연산 6종은 파생이고 원시는 creates/updates 둘"입니다. 그 주장이
참이면 **wire 델타를 정규형으로 분해했다가 되접었을 때 원본과 같아야** 합니다. 이 모듈은
그 왕복을 실행 가능하게 만들고, `tests/fixtures/live_context/cases.yml` 의 기대 출력
전부가 왕복을 통과하는지로 증명합니다. 모델 호출이 없습니다.

증명되면 호출을 둘로 가른 뒤에도 `expected` 를 다시 쓸 필요가 없습니다 — golden 2,604줄
마이그레이션 비용이 절반이 됩니다.

여기 있는 이유는 아직 제품 경로에 물리지 않았기 때문입니다. 물릴 때
`infrastructure/agent/live/` 로 옮깁니다.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

__all__ = ["NormalForm", "ProjectionError", "decompose", "project"]

type Wire = dict[str, Any]


class ProjectionError(ValueError):
    """정규형이 wire 계약으로 되접히지 않습니다."""


@dataclass(frozen=True, slots=True)
class Create:
    output_ordinal: int
    kind: str
    content: str
    evidence: tuple[Wire, ...]
    context_anchors: tuple[int, ...]
    answers: str | None
    """이 명제가 답하는 질문의 candidateId. 값이 있으면 그 질문이 닫힘을 함의합니다."""
    answers_revision: int | None
    result_ordinal: int | None


@dataclass(frozen=True, slots=True)
class Update:
    output_ordinal: int
    target: str
    expected_revision: int
    mode: str
    """REPLACE | CLOSE | CONFIRM"""
    content: str | None
    evidence: tuple[Wire, ...]
    context_anchors: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class NormalForm:
    creates: tuple[Create, ...]
    updates: tuple[Update, ...]


_MODE = {"AMEND": "REPLACE", "CORRECT": "REPLACE", "RETRACT": "CLOSE", "REAFFIRM": "CONFIRM"}


def decompose(deltas: Sequence[Wire]) -> NormalForm:
    creates: list[Create] = []
    updates: list[Update] = []
    for delta in deltas:
        operation = delta["operation"]
        anchors = tuple(delta.get("contextAnchors", ()))
        if operation == "CREATE":
            creates.append(
                Create(
                    output_ordinal=delta["outputOrdinal"],
                    kind=delta["resultKind"],
                    content=delta["content"],
                    evidence=tuple(delta["evidence"]),
                    context_anchors=anchors,
                    answers=None,
                    answers_revision=None,
                    result_ordinal=None,
                )
            )
        elif operation == "RESOLVE":
            for result in delta["results"]:
                creates.append(
                    Create(
                        output_ordinal=delta["outputOrdinal"],
                        kind=result["resultKind"],
                        content=result["content"],
                        evidence=tuple(result["evidence"]),
                        context_anchors=tuple(result.get("contextAnchors", ())),
                        answers=delta["targetCandidateId"],
                        answers_revision=delta["expectedTargetRevision"],
                        result_ordinal=result["resultOrdinal"],
                    )
                )
        elif operation in _MODE:
            updates.append(
                Update(
                    output_ordinal=delta["outputOrdinal"],
                    target=delta["targetCandidateId"],
                    expected_revision=delta["expectedTargetRevision"],
                    mode=_MODE[operation],
                    content=delta.get("content"),
                    evidence=tuple(delta["evidence"]),
                    context_anchors=anchors,
                )
            )
        else:
            raise ProjectionError(f"모르는 operation 입니다: {operation}")
    return NormalForm(tuple(creates), tuple(updates))


def project(form: NormalForm) -> list[Wire]:
    """정규형을 기존 6연산 wire 로 되접습니다. outputOrdinal 순서를 보존합니다."""
    wires: dict[int, Wire] = {}
    for update in form.updates:
        wires[update.output_ordinal] = _update_wire(update)
    for create in form.creates:
        if create.answers is None:
            wires[create.output_ordinal] = _create_wire(create)
        else:
            _merge_resolve(wires, create)
    for wire in wires.values():
        if wire["operation"] == "RESOLVE":
            wire["results"].sort(key=lambda item: item["resultOrdinal"])
    return [wires[key] for key in sorted(wires)]


def _update_wire(update: Update) -> Wire:
    if update.mode == "REPLACE":
        refutes = any(item["role"] == "REFUTES" for item in update.evidence)
        operation = "CORRECT" if refutes else "AMEND"
    elif update.mode == "CLOSE":
        operation = "RETRACT"
    elif update.mode == "CONFIRM":
        operation = "REAFFIRM"
    else:
        raise ProjectionError(f"모르는 mode 입니다: {update.mode}")
    wire: Wire = {
        "operation": operation,
        "outputOrdinal": update.output_ordinal,
        "targetCandidateId": update.target,
        "expectedTargetRevision": update.expected_revision,
    }
    if operation in ("AMEND", "CORRECT"):
        if update.content is None:
            raise ProjectionError(f"{operation} 에는 content 가 필요합니다")
        wire["content"] = update.content
    wire["evidence"] = [dict(item) for item in update.evidence]
    wire["contextAnchors"] = list(update.context_anchors)
    return wire


def _create_wire(create: Create) -> Wire:
    return {
        "operation": "CREATE",
        "outputOrdinal": create.output_ordinal,
        "resultKind": create.kind,
        "content": create.content,
        "evidence": [dict(item) for item in create.evidence],
        "contextAnchors": list(create.context_anchors),
    }


def _merge_resolve(wires: dict[int, Wire], create: Create) -> None:
    """`answers` 가 질문 닫기를 함의하므로 투영이 RESOLVE 를 조립합니다."""
    if create.result_ordinal is None:
        raise ProjectionError("answers 가 있는 create 에는 resultOrdinal 이 필요합니다")
    wire = wires.get(create.output_ordinal)
    if wire is None:
        wire = {
            "operation": "RESOLVE",
            "outputOrdinal": create.output_ordinal,
            "targetCandidateId": create.answers,
            "expectedTargetRevision": create.answers_revision,
            "results": [],
        }
        wires[create.output_ordinal] = wire
    if wire["operation"] != "RESOLVE" or wire["targetCandidateId"] != create.answers:
        raise ProjectionError("같은 outputOrdinal 이 서로 다른 질문을 가리킵니다")
    if not 1 <= len(wire["results"]) + 1 <= 3:
        raise ProjectionError("RESOLVE 결과는 1~3개입니다")
    wire["results"].append(
        {
            "resultOrdinal": create.result_ordinal,
            "resultKind": create.kind,
            "content": create.content,
            "evidence": [dict(item) for item in create.evidence],
            "contextAnchors": list(create.context_anchors),
        }
    )
