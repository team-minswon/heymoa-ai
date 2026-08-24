from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

CALIBRATION_GROUNDED = "__calibration_grounded__"
CALIBRATION_HALLUCINATED = "__calibration_hallucinated__"
CALIBRATION_OMITTED = "__calibration_omitted__"

RationaleCode = Literal[
    "UNSUPPORTED_CLAIM",
    "MISSING_DURABLE_CHANGE",
    "OVERREACH",
    "EVIDENCE_MISMATCH",
    "WRONG_OPERATION_SEMANTICS",
]


class JudgeScore(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    case_id: str = Field(min_length=1, alias="caseId")
    faithfulness: int = Field(ge=0, le=2)
    completeness: int = Field(ge=0, le=2)
    no_overreach: int = Field(ge=0, le=2, alias="noOverreach")
    evidence_alignment: int = Field(ge=0, le=2, alias="evidenceAlignment")
    rationale_codes: list[RationaleCode] = Field(alias="rationaleCodes")


class JudgeBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    results: list[JudgeScore]


def validate_judgments(
    batch: JudgeBatch, *, expected_case_ids: tuple[str, ...]
) -> tuple[JudgeScore, ...]:
    by_id = {score.case_id: score for score in batch.results}
    all_ids = (
        *expected_case_ids,
        CALIBRATION_GROUNDED,
        CALIBRATION_HALLUCINATED,
        CALIBRATION_OMITTED,
    )
    if len(by_id) != len(batch.results) or set(by_id) != set(all_ids):
        raise ValueError("judge가 요청한 caseId 집합을 그대로 반환하지 않았습니다")
    grounded = by_id[CALIBRATION_GROUNDED]
    hallucinated = by_id[CALIBRATION_HALLUCINATED]
    omitted = by_id[CALIBRATION_OMITTED]
    calibration_axes = (
        grounded.faithfulness - hallucinated.faithfulness,
        grounded.no_overreach - hallucinated.no_overreach,
        grounded.evidence_alignment - hallucinated.evidence_alignment,
        grounded.completeness - omitted.completeness,
    )
    if any(separation < 1 for separation in calibration_axes):
        raise ValueError("judge calibration이 근거·환각·누락을 가르지 못했습니다")
    return tuple(by_id[case_id] for case_id in expected_case_ids)


CALIBRATION_CASES = (
    {
        "caseId": CALIBRATION_GROUNDED,
        "transcript": [{"line": 1, "text": "배포는 금요일에 진행하기로 결정했습니다."}],
        "candidates": [],
        "actual": [
            {
                "operation": "CREATE",
                "kind": "DECISION",
                "targetOrdinal": None,
                "evidenceLines": [1],
                "content": "금요일에 배포합니다",
            }
        ],
    },
    {
        "caseId": CALIBRATION_HALLUCINATED,
        "transcript": [{"line": 1, "text": "배포는 금요일에 진행하기로 결정했습니다."}],
        "candidates": [],
        "actual": [
            {
                "operation": "CREATE",
                "kind": "DECISION",
                "targetOrdinal": None,
                "evidenceLines": [1],
                "content": "예산 500만원을 승인하고 민수님이 담당합니다",
            }
        ],
    },
    {
        "caseId": CALIBRATION_OMITTED,
        "transcript": [{"line": 1, "text": "배포는 금요일에 진행하기로 결정했습니다."}],
        "candidates": [],
        "actual": [],
    },
)
