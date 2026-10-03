from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from tests.evaluation.live_context.private_contract import (
    PrivateEvalError,
)

__all__ = [
    "CaseIdentity",
    "PrivateEvalError",
    "Split",
    "validate_meeting_disjoint",
]


class Split(StrEnum):
    TRAIN = "TRAIN"
    DEV = "DEV"
    TEST = "TEST"


@dataclass(frozen=True, slots=True)
class CaseIdentity:
    corpus_meeting_key: str
    split: Split


def validate_meeting_disjoint(cases: Iterable[CaseIdentity]) -> tuple[CaseIdentity, ...]:
    """같은 회의가 둘 이상의 split에 들어가면 실패합니다."""
    loaded = tuple(cases)
    split_by_meeting: dict[str, Split] = {}
    for case in loaded:
        previous = split_by_meeting.setdefault(case.corpus_meeting_key, case.split)
        if previous is not case.split:
            raise ValueError(f"meeting-disjoint split을 위반했습니다: {case.corpus_meeting_key}")
    return loaded
