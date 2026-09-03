from dataclasses import dataclass

from heymoa.application.dto.live.dispatch import PreparedAttempt
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, LaneStatus

__all__ = [
    "BoundaryTransition",
    "DurableTransition",
    "LaneBlockTransition",
    "PreparedTransition",
    "RetryFailureTransition",
    "TerminalTransition",
    "UnknownTransition",
]


@dataclass(frozen=True, slots=True)
class BoundaryTransition:
    note_id: Tsid
    boundary_sequence: int


@dataclass(frozen=True, slots=True)
class RetryFailureTransition:
    attempt: PreparedAttempt


@dataclass(frozen=True, slots=True)
class PreparedTransition:
    attempt: PreparedAttempt
    promotion: bool


@dataclass(frozen=True, slots=True)
class LaneBlockTransition:
    note_id: Tsid
    status: LaneStatus
    failure: str


@dataclass(frozen=True, slots=True)
class UnknownTransition:
    attempt: PreparedAttempt
    failure: str


@dataclass(frozen=True, slots=True)
class TerminalTransition:
    attempt: PreparedAttempt
    status: AttemptStatus
    failure: str | None
    watermark_sequence: int | None


type DurableTransition = (
    BoundaryTransition
    | RetryFailureTransition
    | PreparedTransition
    | LaneBlockTransition
    | UnknownTransition
    | TerminalTransition
)
