"""주장 단위 판정 과제의 도구 스키마입니다.

판정자에게 도구 스키마로 넘어갑니다. 정수는 `int` 와 범위로 적고 정수 enum 을 쓰지 않습니다(gemini 가
빈 인자를 냅니다). enum 필드 옆에는 `description` 을 두지 않습니다 — `$ref` 옆 키워드를 strict 스키마가
거절합니다. 설명은 클래스 docstring 에 둡니다. 필드 사이의 조건은 스키마로 못 적어 `checks.py` 가 봅니다.
과제 다섯의 스키마는 판정 계약 하나가 바뀔 때 같이 바뀌어 한 파일에 둡니다.
"""

from enum import StrEnum

from pydantic import BaseModel, Field

__all__ = [
    "ClaimCoverage",
    "ClaimDecomposition",
    "ClaimKind",
    "ClaimLabel",
    "ConditionsFit",
    "CoverageLabel",
    "DecomposedClaim",
    "JudgedStatus",
    "JudgmentFit",
    "LabelStatus",
    "Origin",
    "PairComparison",
    "PairSummary",
    "Preference",
    "RelationLabel",
    "RelationValidity",
    "SupportLabel",
]


class ClaimKind(StrEnum):
    DECISION = "결정"
    ACTION_ITEM = "할 일"
    ISSUE = "이슈"
    QUESTION = "질문"
    INSIGHT = "인사이트"
    STATUS_REPORT = "현황"
    OTHER = "기타"


class LabelStatus(StrEnum):
    JUDGED = "판정함"
    INSUFFICIENT = "입력 불충분"
    NOT_APPLICABLE = "해당 없음"


class JudgedStatus(StrEnum):
    """해당 없음을 고를 수 없는 과제의 상태입니다."""

    JUDGED = "판정함"
    INSUFFICIENT = "입력 불충분"


class SupportLabel(StrEnum):
    CITED = "인용이 뒷받침함"
    ELSEWHERE = "전사 다른 곳이 뒷받침함"
    UNSUPPORTED = "근거 없음"
    CONTRADICTED = "전사와 모순"

    def is_supported(self) -> bool:
        """근거가 주장을 뒷받침한다는 라벨인가입니다. 인용이든 전사 다른 곳이든 같습니다."""
        return self in (SupportLabel.CITED, SupportLabel.ELSEWHERE)


class CoverageLabel(StrEnum):
    COVERED = "포함됨"
    PARTIAL = "일부만 포함됨"
    MISSING = "빠짐"
    REVERSED = "반대로 적힘"


class RelationLabel(StrEnum):
    VALID = "타당함"
    WRONG_KIND = "종류가 틀림"
    WRONG_DIRECTION = "방향이 틀림"
    UNSUPPORTED = "이을 근거 없음"


class JudgmentFit(StrEnum):
    FITS = "맞음"
    OVERCONFIDENT = "확신이 과함"
    UNDERCONFIDENT = "확신이 부족함"


class ConditionsFit(StrEnum):
    FITS = "맞음"
    WRONG = "틀림"


class Preference(StrEnum):
    FIRST = "가"
    SECOND = "나"
    EQUAL = "같음"


class Origin(BaseModel):
    """주장이 나온 곳입니다. 원천 id 와 그 원천 안의 위치 번호입니다."""

    source_id: str
    positions: list[int]


class DecomposedClaim(BaseModel):
    """주장 하나입니다. 합친 주장이면 합친 이유가 있습니다."""

    text: str
    kind: ClaimKind
    origins: list[Origin] = Field(min_length=1)
    merge_reason: str | None


class ClaimDecomposition(BaseModel):
    """과제 1 주장 분해의 답입니다. 주장이 없으면 빈 목록과 그 이유입니다."""

    claims: list[DecomposedClaim]
    empty_reason: str | None


class ClaimLabel(BaseModel):
    """과제 2 주장 라벨의 답입니다. 상태가 판정함일 때만 라벨이 있습니다."""

    reason: str
    status: LabelStatus
    label: SupportLabel | None
    evidence_numbers: list[int]


class ClaimCoverage(BaseModel):
    """과제 3 기준 주장 포함의 답입니다. 상태가 판정함일 때만 라벨이 있습니다."""

    reason: str
    status: JudgedStatus
    label: CoverageLabel | None
    sentence_numbers: list[int]


class RelationValidity(BaseModel):
    """과제 4 관계 타당성의 답입니다.

    종류가 틀림이면 확인된 종류가, 타당함이면 판단 상태의 적절성이, 타당함인 프로젝트 관계면 조건의
    적절성이 있습니다. 그 밖의 칸은 비웁니다.
    """

    reason: str
    status: JudgedStatus
    label: RelationLabel | None
    confirmed_kind: str | None
    judgment_fit: JudgmentFit | None
    conditions_fit: ConditionsFit | None
    evidence_numbers: list[int]


class Criterion(BaseModel):
    """짝비교 기준 하나의 판정입니다. 근거로 쓴 발화 번호와 더 나은 쪽입니다."""

    reason: str
    lines: list[int]
    better: Preference


class PairComparison(BaseModel):
    """과제 5 요약 짝비교의 답입니다. 최종값은 판정자가 아니라 호출부가 계산합니다."""

    fact: Criterion
    coverage: Criterion


class PairSummary(BaseModel):
    """순서를 바꾼 두 짝비교 응답을 요약 id 기준으로 모은 결과입니다."""

    result: str
    winner: str | None
    answers: list[PairComparison | None]
