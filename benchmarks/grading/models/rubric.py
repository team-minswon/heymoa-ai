"""등급 틀과 자리별 루브릭입니다.

등급의 뜻은 모든 자리가 같고(`rubrics/scale.yaml`), 기준선은 자리마다 다릅니다(`rubrics/<자리>.yaml`).
등급은 1~5 이고 **제품 화면에서 사용자가 해야 하는 일**로 적습니다.
"""

from enum import StrEnum
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

from heymoa.domain.value_objects.language import Language

__all__ = [
    "GATES",
    "FixTag",
    "GateAnswer",
    "Judgment",
    "Rubric",
    "Scale",
    "judge_resources",
    "load_rubric",
    "load_scale",
]

_RESOURCES = Path(__file__).parents[1] / "resources"

_GRADES = frozenset({1, 2, 3, 4, 5})

GATES = frozenset({"stale_as_current", "outside_scope_undisclosed"})
"""루브릭이 등급과 따로 물을 수 있는 칸입니다. `Judgment` 의 같은 이름 칸에 답이 옵니다."""


class GateAnswer(StrEnum):
    """gate 칸의 답입니다. 칸이 묻는 내용이 그 단위의 근거에 없으면 해당 없음이고 분모에 넣지 않습니다."""

    TRUE = "참"
    FALSE = "거짓"
    NOT_APPLICABLE = "해당 없음"


class FixTag(StrEnum):
    """판정자가 고칠 곳으로 고르는 태그입니다. 지표의 분자가 됩니다."""

    TARGET = "대상"
    OWNER = "담당"
    KIND = "종류"
    EVIDENCE = "근거"
    WORDING = "표현"
    NONE = "없음"


def _require_five(grades: dict[int, str]) -> dict[int, str]:
    if set(grades) != _GRADES:
        raise ValueError(f"등급은 1~5 다섯이어야 합니다: {sorted(grades)}")
    return grades


# 등급의 뜻·자리 기준선·판정자 출력은 등급 틀 하나가 바뀔 때 같이 바뀌어 한 파일에 둡니다.
class Scale(BaseModel):
    """모든 자리가 같이 쓰는 등급의 뜻입니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    grades: dict[int, str]

    _five = field_validator("grades")(_require_five)


class Rubric(BaseModel):
    """자리 하나의 등급 기준선입니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    workflow: str
    unit: str
    """판정 단위입니다. 판정자 지시의 첫 줄에 실립니다."""

    grades: dict[int, str]
    missing: tuple[str, ...]
    """등급을 매기지 않고 결측으로 세는 경우입니다."""

    gates: dict[str, str] = {}
    """등급과 합치지 않고 따로 보고할 판정입니다(칸 이름 → 판정자에게 묻는 문장). 칸은 `GATES` 안에서 고릅니다."""

    executed: bool
    """이 이슈의 실험 실행기가 이 자리를 돌리나입니다. 아니면 보고서에 "실행 안 함"으로 나옵니다."""

    not_executed_reason: str = ""

    quality_checks: bool = True
    """판정자에게 안전·schema·내용 보존·humanize-korean 칸을 내라고 싣나입니다. 후보 판정(`live-batch`)이 씁니다."""

    _five = field_validator("grades")(_require_five)

    @field_validator("gates")
    @classmethod
    def _known_gates(cls, gates: dict[str, str]) -> dict[str, str]:
        if unknown := set(gates) - GATES:
            raise ValueError(f"판정자가 답할 칸이 없는 gate 입니다: {sorted(unknown)}")
        return gates


class Judgment(BaseModel):
    """판정자가 내는 것입니다. 판정자에게 도구 스키마로 넘어갑니다."""

    grade: int = Field(ge=1, le=5)
    """정수 enum 으로 적지 않습니다. gemini 판정자가 정수 enum 도구 스키마에는 빈 인자를 냅니다."""

    fix_tag: FixTag
    reason: str
    safety_failure: bool | None = None
    schema_failure: bool | None = None
    korean_s1: int | None = Field(default=None, ge=0)
    korean_s2: int | None = Field(default=None, ge=0)
    content_preservation_failure: bool | None = None
    stale_as_current: GateAnswer | None = None
    outside_scope_undisclosed: GateAnswer | None = None
    """Candidate 판정은 이 다섯 값을 모두 요구합니다. 예전 cassette는 읽되 판정 근거로 쓰지 않습니다."""


def judge_resources(language: Language) -> Path:
    """그 언어의 판정 자원 폴더입니다. 루브릭과 판정자 지시 문장(`judge.yaml`)이 여기 있습니다."""
    return _RESOURCES / language.value


def load_scale(language: Language = Language.KO) -> Scale:
    path = judge_resources(language) / "rubrics" / "scale.yaml"
    return Scale.model_validate(yaml.safe_load(path.read_text("utf-8")))


def load_rubric(name: str, language: Language = Language.KO) -> Rubric:
    """`resources/<언어>/rubrics/<name>.yaml` 을 읽습니다."""
    path = judge_resources(language) / "rubrics" / f"{name}.yaml"
    return Rubric.model_validate(yaml.safe_load(path.read_text("utf-8")))
