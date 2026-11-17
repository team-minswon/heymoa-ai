"""실시간 기록 한 줄에서 대조가 쓰는 산출을 읽습니다.

기록 모양은 `LiveAdapter` 가 정합니다. 변경은 `Change` 를 JSON 으로 옮긴 것에 `proposal_ids` 를 더했고,
배치마다 적용 뒤 원장 명제(`proposals`)가 실립니다. 세 모양은 기록 한 줄을 읽은 결과 하나라 한 파일에 둡니다.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from benchmarks.experiment.recording import Row
from heymoa.domain.value_objects.proposals.change import Operation

__all__ = ["CitationPairs", "Produced", "ProducedUnit", "ProducedUpdate", "read_produced"]

type CitationPairs = frozenset[tuple[int, str]]
"""인용의 (발화 sequence, 역할) 쌍입니다."""


@dataclass(frozen=True, slots=True)
class ProducedUnit:
    """산출 명제를 세운 자리입니다. CREATE 거나 RESOLVE 의 답입니다."""

    position: int
    """기록 전체에서 몇 번째 변경인가입니다. 같은 RESOLVE 의 답들은 같은 값입니다."""
    proposal_id: str
    kind: str
    content: str
    citations: CitationPairs


@dataclass(frozen=True, slots=True)
class ProducedUpdate:
    """기존 명제를 바꾼 산출 변경입니다."""

    position: int
    operation: Operation
    proposal_id: str
    content: str
    """바꾼 뒤의 내용입니다. 내용을 안 싣는 연산은 대상의 내용입니다."""
    citations: CitationPairs
    """RESOLVE 는 답들의 인용을 합친 것입니다."""
    answers: frozenset[str]


@dataclass(frozen=True, slots=True)
class Produced:
    batches: tuple[tuple[int, int], ...]
    units: tuple[ProducedUnit, ...]
    updates: tuple[ProducedUpdate, ...]
    final: dict[str, dict[str, Any]]
    """마지막 배치 뒤 원장의 명제를 id 로 엮은 것입니다."""


def read_produced(row: Row) -> Produced:
    """원장을 기록한 성공 행을 읽습니다. 실패 행과 원장이 없는 행은 부르는 쪽이 거릅니다."""
    changes = [change for batch in row["batches"] for change in batch["changes"]]
    read = [_read_change(position, change) for position, change in enumerate(changes)]
    last = row["batches"][-1]["proposals"] if row["batches"] else []
    return Produced(
        batches=tuple((batch["from"], batch["to"]) for batch in row["batches"]),
        units=tuple(unit for units, _ in read for unit in units),
        updates=tuple(update for _, update in read if update is not None),
        final={head["id"]: head for head in last},
    )


def _read_change(
    position: int, change: dict[str, Any]
) -> tuple[list[ProducedUnit], ProducedUpdate | None]:
    ids = change["proposal_ids"]
    operation = Operation(change["operation"])
    citations = _pairs(change["citations"])
    if operation is Operation.CREATE:
        return [ProducedUnit(position, ids[0], change["kind"], change["content"], citations)], None
    answers = [
        ProducedUnit(
            position, proposal_id, result["kind"], result["content"], _pairs(result["citations"])
        )
        for proposal_id, result in zip(ids[1:], change["results"], strict=True)
    ]
    content = change["content"] or change["target"]["content"]
    merged = citations.union(*(answer.citations for answer in answers))
    return answers, ProducedUpdate(position, operation, ids[0], content, merged, frozenset(ids[1:]))


def _pairs(citations: Sequence[dict[str, Any]]) -> CitationPairs:
    return frozenset(
        (citation["utterance"]["sequence"], citation["role"]) for citation in citations
    )
