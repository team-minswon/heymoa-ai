"""Candidate 실행 phase의 순서와 holdout 부분입니다."""

from enum import StrEnum

__all__ = ["ExperimentPhase", "HoldoutPart"]


class ExperimentPhase(StrEnum):
    DESIGN_REVIEW = "design_review"
    SMOKE_1 = "smoke_1"
    SMOKE_2 = "smoke_2"
    SMOKE_4 = "smoke_4"
    HOLDOUT_A = "holdout_a"
    HOLDOUT_B = "holdout_b"


class HoldoutPart(StrEnum):
    NONE = "none"
    A = "a"
    B = "b"
