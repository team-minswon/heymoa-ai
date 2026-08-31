"""모델 출력을 server wire 계약의 6연산으로 투영합니다.

apply payload 는 **무변경**입니다. 연산 이름은 모델이 고른 것이 아니라 여기서 파생됩니다.

    updates[REPLACE] + evidence 에 REFUTES 있음  →  CORRECT
    updates[REPLACE] + REFUTES 없음              →  AMEND
    updates[CLOSE]                               →  RETRACT
    updates[CONFIRM]                             →  REAFFIRM
    creates[answers=null]                        →  CREATE
    creates[answers=Q] 를 Q 로 묶음               →  RESOLVE { target: Q, results: [...] }

`RESOLVE` 는 원시 연산이 아니라 **복합**이었습니다. 질문 닫기가 `answers` 에 함의되어 있으므로
투영이 조립하고, 같은 Q 를 가리키는 것들은 한 출력에서 나오므로 갈라질 수 없습니다 —
"질문 해소는 apply 단위로 원자적"이라는 기존 요구와 자동으로 맞습니다.

`expectedTargetRevision` 은 모델이 내지 않습니다. `target` 이 정해지면 snapshot 이 아는 값이라
옮겨 적게 할 이유가 없고, 옮겨 적게 했을 때 실측에서 `INVALID_TARGET_REVISION` 이 4건 났습니다.

## 지역 번호를 전역으로 되돌립니다

모델이 보는 것은 **이번 cycle 안의 번호**입니다 — 줄은 batch 안 1..N, 후보는 shortlist 안
1..12. 스키마를 상수로 유지하려면 문법에 전역 값이 들어가면 안 되기 때문입니다
(`output.py` 참조). 여기서 되돌립니다.

    줄    window 수 + 지역 번호      batch 는 line_map 의 꼬리입니다
    후보  slots[지역 번호 - 1]       shortlist 순서가 곧 슬롯 번호입니다

범위를 벗어난 번호는 `UNKNOWN_LINE`·`UNKNOWN_ORDINAL` 로 걸립니다. 실값 enum 이 문법으로
막던 것을 사후로 내린 것이고, **그 대가로 스키마가 상수가 되어 캐시를 삽니다.**
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from heymoa.application.dto.live_context import CandidateHead, DroppedDelta, JsonValue
from heymoa.domain.value_objects.live_context import DropReason
from heymoa.infrastructure.agent.live.contract.output import Create, Parsed, Update

__all__ = ["ProjectedOutput", "project"]

_UNKNOWN_ORDINAL = 0
"""슬롯이 범위 밖일 때 채웁니다. `UNKNOWN_ORDINAL` 로 먼저 걸립니다."""
_UNKNOWN_REVISION = 0
_MAX_EVIDENCE = 3
"""wire 계약의 evidence 상한입니다(`wire.py`)."""


@dataclass(frozen=True, slots=True)
class ProjectedOutput:
    deltas: tuple[JsonValue, ...]
    drops: tuple[DroppedDelta, ...]

    raw_count: int
    """낸 delta 수입니다. 버린 것도 셉니다.

    server 가 `deltas + drops` 로 다시 계산해 대조하므로 이 둘의 합이어야 합니다.
    **묶기가 이 수를 줄이지 않게 하려고 drop 까지 셉니다.**

    RESOLVE 로 묶인 답이 몇 개였는지는 `semantic_unit_count` 가 답 하나마다 1 을 먹어
    보존합니다. 다만 그것은 **수락된 것만** 세므로 모델이 낸 명제 수와는 다릅니다."""

    analysis: str = ""
    """투영은 나르기만 합니다. 기록층이 받아야 침묵한 cycle이 왜 침묵했는지 볼 수 있습니다.
    wire payload에는 안 실립니다 — 외부 계약이 아닙니다."""


def project(
    parsed: Parsed,
    slots: Sequence[CandidateHead],
    heads: Mapping[int, CandidateHead],
    window_count: int,
) -> ProjectedOutput:
    deltas: list[JsonValue] = []
    resolves: dict[int, dict[str, Any]] = {}

    for update in parsed.updates:
        # 같은 target 이 두 번 나오는 것을 여기서 거르지 **않습니다.** `resolve.py` 가 이미
        # `DUPLICATE_TARGET` 으로 잡는 계약이고, 여기서 먼저 건너뛰면 그 사유가 안 남아
        # 조용히 사라집니다. 스키마로는 못 막는 종류라 사후 검증이 유일한 자리입니다.
        deltas.append(_update(update, _ordinal(slots, update.target), heads, window_count))
    for create in parsed.creates:
        if create.answers is None:
            deltas.append(_create(create, window_count))
            continue
        merged = _resolve(create, _ordinal(slots, create.answers), heads, resolves, window_count)
        if merged is not None:
            deltas.append(merged)

    malformed = tuple(
        DroppedDelta(len(deltas) + position, DropReason.SCHEMA_INVALID, item.raw)
        for position, item in enumerate(parsed.dropped)
    )
    # **모델이 낸 항목 수가 아니라 낸 delta 수입니다.** RESOLVE 묶기가 항목 둘을 하나로
    # 만드는데, server 는 이 값을 `deltas + drops` 로 다시 계산해 대조합니다. 항목 수를
    # 보내면 묶인 cycle 마다 apply 전체가 `REJECTED_INVALID` 입니다.
    return ProjectedOutput(tuple(deltas), malformed, len(deltas) + len(malformed), parsed.analysis)


def _ordinal(slots: Sequence[CandidateHead], slot: int) -> int:
    """슬롯 번호를 전역 ordinal 로 되돌립니다. 범위 밖이면 존재하지 않는 값을 냅니다."""
    if 1 <= slot <= len(slots):
        return slots[slot - 1].ordinal
    return _UNKNOWN_ORDINAL


def _evidence(item: Create | Update, window_count: int) -> list[dict[str, Any]]:
    return [{"role": entry.role, "line": window_count + entry.line} for entry in item.evidence]


def _create(create: Create, window_count: int) -> dict[str, Any]:
    return {
        "operation": "CREATE",
        "resultKind": create.kind,
        "content": create.content,
        "evidence": _evidence(create, window_count),
        "contextAnchors": [],
    }


def _update(
    update: Update,
    ordinal: int,
    heads: Mapping[int, CandidateHead],
    window_count: int,
) -> dict[str, Any]:
    operation = _operation(update)
    evidence = _evidence(update, window_count)
    if operation == "CORRECT":
        evidence = _with_supports(evidence)
    wire: dict[str, Any] = {
        "operation": operation,
        "targetOrdinal": ordinal,
        "expectedTargetRevision": _revision(ordinal, heads),
        "evidence": evidence,
        "contextAnchors": [],
    }
    if operation in ("AMEND", "CORRECT"):
        wire["content"] = update.content
    return wire


def _operation(update: Update) -> str:
    """정정인지 보완인지를 모델에게 다시 묻지 않습니다. **evidence 가 이미 말했습니다.**

    `REFUTES` 는 "지금 발화가 기존 후보를 뒤집는다"이고 그것이 곧 CORRECT 의 정의입니다.
    모드로 한 번 더 받으면 같은 사실을 두 곳에서 받게 되고, 어긋나면 delta 가 죽습니다.
    """
    if update.mode == "CLOSE":
        return "RETRACT"
    if update.mode == "CONFIRM":
        return "REAFFIRM"
    return "CORRECT" if any(entry.role == "REFUTES" for entry in update.evidence) else "AMEND"


def _with_supports(evidence: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """CORRECT 는 SUPPORTS 와 REFUTES 가 둘 다 있어야 apply 를 통과합니다.

    **옛 내용을 뒤집는 그 발화가 새 내용의 근거입니다.** 모델에게 두 번 묻지 않고 첫
    `REFUTES` 와 같은 줄로 파생합니다 — 연산 자체를 evidence 에서 파생하는 것의 연장입니다.
    상한(3건)이면 파생하지 않고 검증이 drop 합니다.
    """
    if any(item["role"] == "SUPPORTS" for item in evidence) or len(evidence) >= _MAX_EVIDENCE:
        return evidence
    refutes = next(item for item in evidence if item["role"] == "REFUTES")
    return [*evidence, {"role": "SUPPORTS", "line": refutes["line"]}]


def _resolve(
    create: Create,
    ordinal: int,
    heads: Mapping[int, CandidateHead],
    resolves: dict[int, dict[str, Any]],
    window_count: int,
) -> dict[str, Any] | None:
    result = {
        "resultKind": create.kind,
        "content": create.content,
        "evidence": _evidence(create, window_count),
        "contextAnchors": [],
    }
    existing = resolves.get(ordinal)
    if existing is not None:
        existing["results"].append(result)
        return None  # 같은 질문을 가리키는 것들은 하나의 RESOLVE 로 묶입니다
    wire = {
        "operation": "RESOLVE",
        "targetOrdinal": ordinal,
        "expectedTargetRevision": _revision(ordinal, heads),
        "results": [result],
    }
    resolves[ordinal] = wire
    return wire


def _revision(ordinal: int, heads: Mapping[int, CandidateHead]) -> int:
    head = heads.get(ordinal)
    return head.revision if head is not None else _UNKNOWN_REVISION
