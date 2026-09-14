"""후보 hash에 묶인 독립 설계검토입니다."""

from enum import StrEnum
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

from benchmarks.experiment.candidate_bundle import CandidateBundle, bundle_hash

__all__ = [
    "DesignReview",
    "HoldoutAExposure",
    "ReviewStatus",
    "load_review",
    "review_problems",
]


class ReviewStatus(StrEnum):
    PENDING = "PENDING"
    APPROVE = "APPROVE"
    REQUEST_CHANGES = "REQUEST_CHANGES"


class HoldoutAExposure(StrEnum):
    ENFORCE_SINGLE = "ENFORCE_SINGLE"
    ALLOW_REUSE = "ALLOW_REUSE"


class DesignReview(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    candidate_bundle: str = Field(min_length=1)
    bundle_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    status: ReviewStatus
    reviewer: str = Field(min_length=1)
    findings: tuple[str, ...] = ()
    holdout_a_exposure: HoldoutAExposure | None = None


def load_review(path: Path) -> DesignReview:
    """설계검토 YAML을 읽습니다."""
    return DesignReview.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def review_problems(bundle: CandidateBundle, review: DesignReview) -> tuple[str, ...]:
    """현재 후보가 독립 검토의 승인을 그대로 받았는지 확인합니다."""
    problems = []
    if review.candidate_bundle != bundle.candidate_bundle:
        problems.append("design review가 다른 candidate bundle을 가리킵니다")
    if review.bundle_hash != bundle_hash(bundle):
        problems.append("design review 뒤 candidate bundle hash가 바뀌었습니다")
    if review.status is not ReviewStatus.APPROVE:
        problems.append(f"design review가 APPROVE가 아닙니다: {review.status.value}")
    elif review.holdout_a_exposure is None:
        problems.append("design review가 holdout A 단일 노출 여부를 판정하지 않았습니다")
    return tuple(problems)
