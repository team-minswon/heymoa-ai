"""판정 결과를 실행 폴더에 남깁니다. 등급 판정자·규칙 층·주장 판정자가 한 줄씩 씁니다.

**판정을 못 한 단위도 한 줄입니다.** 등급이 비고 무엇이 터졌는지 적습니다. 빼면 결측이 분모에서
조용히 사라집니다. 보고서는 이 파일들만 읽고 판정자를 다시 부르지 않습니다.
"""

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Self

from benchmarks.experiment.recording import ExperimentFolder, Row
from benchmarks.grading.models.rubric import GateAnswer
from benchmarks.grading.rule_checks import RuleCheck

if TYPE_CHECKING:
    from _typeshed import DataclassInstance

__all__ = ["ClaimLog", "ClaimRecord", "GradeLog", "GradeRecord", "RuleCheckLog", "RuleCheckRecord"]


@dataclass(frozen=True, slots=True)
class GradeRecord:
    """판정 단위 하나입니다."""

    condition: str
    case_id: str
    unit_id: str
    rubric: str
    grade: int | None
    """판정을 못 했으면 해당 없음입니다."""

    fix_tag: str | None
    reason: str
    """판정 이유이거나, 판정을 못 했으면 무엇이 터졌는지입니다."""

    safety_failure: bool | None = None
    schema_failure: bool | None = None
    korean_s1: int | None = None
    korean_s2: int | None = None
    content_preservation_failure: bool | None = None
    """Candidate gate가 쓰는 구조화 품질 판정입니다. 비면 결측이며 통과로 세지 않습니다."""

    stale_as_current: str | bool | None = None
    outside_scope_undisclosed: str | bool | None = None
    """루브릭 gate 의 답(`GateAnswer` 값)입니다. 묻지 않은 자리는 비어 있고, 옛 기록은 참/거짓 불리언입니다."""

    def gate_answer(self, gate: str) -> GateAnswer | None:
        """gate 칸 하나의 답입니다. 옛 기록의 불리언은 참·거짓으로 읽습니다."""
        value = getattr(self, gate)
        if isinstance(value, bool):
            return GateAnswer.TRUE if value else GateAnswer.FALSE
        return None if value is None else GateAnswer(value)


@dataclass(frozen=True, slots=True)
class RuleCheckRecord:
    """규칙 층 판정 한 줄입니다. `needs_judge` 인 줄은 통과로 세지 않습니다."""

    condition: str
    case_id: str
    rule: str
    unit: str
    verdict: str
    reason: str
    needs_judge: bool

    @classmethod
    def of(cls, row: Row, check: RuleCheck) -> Self:
        return cls(
            row["condition"],
            row["case_id"],
            str(check.rule),
            check.unit,
            check.verdict.value,
            check.reason,
            check.needs_judge,
        )


@dataclass(frozen=True, slots=True)
class ClaimRecord:
    """주장 단위 판정 한 줄입니다. 과제 하나를 판정 단위 하나에 부른 결과입니다."""

    condition: str
    case_id: str
    unit_id: str
    """판정 단위를 낸 산출입니다. 요약·배치·턴·관계 하나입니다."""

    task: str
    """과제 이름(`ClaimTask`)입니다. 판정 입력을 못 만든 줄은 `input` 입니다."""

    role: str
    """주장이 제품 산출(`candidate`)에서 나왔나 기준 요약(`reference`)에서 나왔나입니다."""

    claim_id: str | None
    claim: str | None
    outcome: str
    reason: str
    output: dict[str, Any] | None
    """검사를 통과한 판정자 답입니다. 판정하지 않았거나 실패했으면 비어 있습니다."""

    raw: dict[str, Any] | None
    """판정자가 낸 도구 인자 원문입니다. 형식이나 검사를 어긴 답도 남습니다."""

    cited: bool | None
    """라벨 판정의 주장에 인용이 있었나입니다."""

    recovered_by_proposal: bool | None = None
    """포함 판정의 기준 주장을 누적 명제 근거가 회수했나입니다."""


class _RecordLog[T: "DataclassInstance"]:
    """실행 폴더의 jsonl 하나입니다. 한 줄이 기록 하나입니다."""

    def __init__(self, path: Path, kind: type[T]) -> None:
        self._path = path
        self._kind = kind

    def reset(self) -> None:
        """새로 채점합니다. 앞 채점을 이어 붙이면 판정자가 바뀐 줄이 섞입니다."""
        self._path.write_text("", encoding="utf-8")

    def append(self, record: T) -> None:
        with self._path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(asdict(record), ensure_ascii=False, sort_keys=True) + "\n")

    def read(self) -> tuple[T, ...]:
        if not self._path.is_file():
            return ()
        lines = self._path.read_text(encoding="utf-8").splitlines()
        return tuple(self._kind(**json.loads(line)) for line in lines if line.strip())


class GradeLog(_RecordLog[GradeRecord]):
    """실행 폴더의 `grades.jsonl` 입니다."""

    def __init__(self, folder: Path) -> None:
        super().__init__(ExperimentFolder(folder).grades, GradeRecord)


class RuleCheckLog(_RecordLog[RuleCheckRecord]):
    """실행 폴더의 `rule-checks.jsonl` 입니다."""

    def __init__(self, folder: Path) -> None:
        super().__init__(ExperimentFolder(folder).rule_checks, RuleCheckRecord)


class ClaimLog(_RecordLog[ClaimRecord]):
    """실행 폴더의 `claims.jsonl` 입니다."""

    def __init__(self, folder: Path) -> None:
        super().__init__(ExperimentFolder(folder).claims, ClaimRecord)
