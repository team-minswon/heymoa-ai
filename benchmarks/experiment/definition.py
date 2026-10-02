"""실험 하나가 무엇을 바꾸고 무엇으로 판정하는지입니다.

**판정 기준을 결과 보기 전에 적습니다.** 돌려 보고 나서 기준을 고르면 그 실험은 무엇을 물었는지
말할 수 없게 됩니다. 판정 기준 필드가 비면 띄우기 전에 막습니다.
"""

from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from benchmarks.cassette.store import Mode
from benchmarks.experiment.candidate_bundle_phase import ExperimentPhase, HoldoutPart

__all__ = [
    "INITIAL_BANDS",
    "BaselineReference",
    "Condition",
    "Variable",
    "Experiment",
    "Workflow",
    "load_experiment",
]

INITIAL_BANDS = "bands-initial.yaml"
"""spec 의 초기 해석 구간입니다(`benchmarks/report/` 안). 다른 구간을 고르면 이유를 적어야 합니다."""


class Kind(StrEnum):
    """무엇을 하는 실험인가입니다. 유형마다 요구하는 것이 다릅니다.

    전부에 판정 기준을 요구하면 한 번 돌려 보는 일을 못 하고, 아무것도 요구하지 않으면 판정에
    쓸 실험이 근거 없이 섭니다. 유형을 적게 해서 그 실험이 무엇을 할 것인지 먼저 말하게 합니다.
    """

    PROBE = "probe"
    """탐색입니다. 조건 하나로도 돌고 판정 기준이 없어도 됩니다. **판정에 쓰지 않습니다.**"""

    BASELINE = "baseline"
    """기준선 측정입니다. 조건 하나입니다. 비교할 상대가 아직 없습니다."""

    COMPARISON = "comparison"
    """비교입니다. 조건이 둘 이상이거나, 조건 하나와 기준선 결과를 가리키고, 판정 기준을 결과 보기 전에 적습니다."""


class Workflow(StrEnum):
    """무엇을 재는 실험인가입니다. 자리마다 입력과 채점이 다릅니다."""

    ANALYSIS = "analysis"
    CHAT = "chat"
    LIVE = "live"
    MEETING_RELATION = "meeting_relation"
    """회의 뒤 분석의 RELATIONS 영역입니다."""
    MEETING_EVALUATION = "meeting_evaluation"
    """회의 뒤 분석의 EVALUATION 영역입니다."""
    MEETING_SUMMARY = "meeting_summary"
    """회의 뒤 분석의 SUMMARY 영역입니다. 제품처럼 같은 요청의 RELATIONS 위에 섭니다."""
    SUMMARY_LOSS = "summary_loss"
    """실시간 누적 명제로 만든 회의 요약을 병합 전 전체 전사 요약과 비교합니다."""
    PROJECT_RELATION = "project_relation"
    """회의 명제 → 프로젝트 승인 항목 관계와 할 일 변경입니다. 회의 안 관계(RELATIONS)와 다른 자리입니다."""

    PROJECT_SUMMARY = "project_summary"
    """프로젝트 개념 요약(`POST /project-analyses`)입니다."""


class Variable(StrEnum):
    """무엇을 흔드는가입니다. **한 실험에 하나입니다.**

    둘을 같이 바꾸면 어느 쪽이 효과를 냈는지 그 실험이 답하지 못합니다.
    """

    PROMPT = "prompt"
    MODEL = "model"
    INPUT = "input"
    BUDGET = "budget"
    STRUCTURE = "structure"
    """코드 구조입니다. 기준선이 다른 커밋이고, 구조가 쓰는 정책 값(`context` 등)이 같이 바뀌어도 선언한 차이로 봅니다."""


class Condition(BaseModel):
    """비교할 조건 하나입니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1)
    overrides: dict[str, Any] = Field(default_factory=dict)
    """배포 정책에서 덮어쓸 값입니다. 비면 배포 그대로이고 그것이 기준선입니다."""

    prompts: dict[str, str] = Field(default_factory=dict)
    """프롬프트 이름 → 정의 파일 옆의 프롬프트 파일 경로입니다. 파일 내용이 그 이름의 프롬프트로
    주입됩니다. 같은 이름을 `overrides` 의 `prompt_fallbacks.<이름>` 으로도 주면 띄우기 전에 막습니다."""


class Criteria(BaseModel):
    """판정 기준입니다. 실험을 띄우기 전에 채웁니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    question: str = Field(min_length=1)
    metric: str = Field(min_length=1)
    unit: str = Field(min_length=1, description="지표를 세는 자연 단위입니다")
    decision: str = Field(min_length=1, description="어떤 값이면 무엇으로 판정하는가입니다")
    n_min: int = Field(ge=1)
    """설정의 표본 하한(`experiment.minimum_samples`)과는 띄우기 전 검사가 대조합니다."""

    measurable: bool = Field(description="띄우기 전에 주 지표를 잴 수 있는지 확인했나입니다")
    baseline_measured: bool = Field(description="기준선을 실측했나입니다")


class BaselineReference(BaseModel):
    """한 번 돌린 기준선 결과를 가리킵니다. 비교마다 기준선을 다시 돌리지 않으려는 것입니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    lane: Workflow
    """기준선 결과의 자리입니다. 결과 버킷에서 자리별로 받습니다. 요약 손실만 후보와 다른 analysis 자리를
    받습니다."""

    run: str = Field(pattern=r"^[A-Za-z0-9_][A-Za-z0-9._-]*$")
    """결과 폴더 이름(`e001-<이름>-<날짜>-<자리>`)입니다. 로컬 결과 자리와 버킷에서 이 이름으로 찾습니다."""

    code_rev: str = Field(pattern=r"^[0-9a-f]{7,40}$")
    """기준선을 돌린 코드 커밋입니다. 기록의 커밋과 앞에서부터 일치해야 합니다. 결과 폴더 번호는 브랜치마다
    따로 세서 이름만으로는 다른 결과를 가리킬 수 있습니다."""

    runtime_binding_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    """Candidate paired baseline이면 실제 실행 설정의 동결 hash입니다."""

    result_artifact: str | None = Field(default=None, pattern=r"^[A-Za-z0-9._-]+\.json$")
    """Candidate paired baseline의 case별 결과 artifact 이름입니다."""


class Experiment(BaseModel):
    """실험 정의 한 장입니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(
        min_length=1,
        pattern=r"^[a-z][a-z0-9-]*$",
        description="무엇을 재는지 알려주는 영문 이름입니다. 번호는 실행이 붙입니다",
    )
    """**번호를 여기 적지 않습니다.** 손으로 매기면 같은 번호를 두 번 쓰게 되고, 그때 어느
    쪽 기록인지 이름으로 못 가립니다. 실행이 결과 폴더를 세어 다음 번호를 붙입니다."""
    kind: Kind
    """무엇을 하는 실험인가입니다. 기본값을 두지 않습니다 — 안 적으면 무엇을 할 것인지
    정하지 않은 채로 돌게 됩니다."""

    workflow: Workflow
    variable: Variable
    dataset: str = Field(min_length=1)
    mode: Mode = Mode.REPLAY
    conditions: tuple[Condition, ...] = Field(min_length=1)
    baseline: BaselineReference | None = None
    """비교할 기준선 결과입니다. 있으면 조건 하나만 돌리고 기준선 조건을 다시 부르지 않습니다."""

    criteria: Criteria | None = None
    needs_index: bool = False
    """검색이나 선별이 판정 대상인가입니다. 참이면 벡터와 실물 인덱스가 필요합니다."""

    max_usd: Decimal | None = Field(default=None, gt=0)
    """이 실험 이름이 원장 전체에서 쓸 수 있는 추정 USD 입니다. 게이트웨이로 나가는 모드는 이것이
    있어야 뜹니다. **실행 한 번의 상한이 아닙니다** — 다시 돌리면 남은 값만 씁니다. 부동소수
    오차를 피하려고 문자열로 적습니다."""

    max_cases: int | None = Field(default=None, gt=0)
    """데이터셋에서 앞에서부터 이만큼만 돕니다. 비면 전부입니다. 표본을 1·2·4 로 늘려 가며 한
    케이스의 비용과 시간을 먼저 볼 때 씁니다 — 판정에 쓸 실험은 표본 하한을 넘겨야 합니다."""

    bands: str = Field(default=INITIAL_BANDS, pattern=r"^[a-z0-9-]+\.yaml$")
    """보고서가 판정에 쓸 구간 파일입니다(`benchmarks/report/` 안). **결과를 보기 전에 정의에 적어서**
    실행 폴더의 정의 스냅숏이 사전등록이 됩니다."""

    bands_reason: str | None = None
    """초기값이 아닌 구간을 고른 이유입니다. 보고서 머리에 그대로 실립니다."""

    candidate_bundle: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_./-]+\.yaml$")
    design_review: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_./-]+\.yaml$")
    experimental_lane: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9._-]*$")
    phase: ExperimentPhase | None = None
    holdout: HoldoutPart = HoldoutPart.NONE
    comparison_identity: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def require_unique_condition_names(self) -> "Experiment":
        """조건 이름이 겹치지 않는지 확인합니다.

        실행이 조건마다 정책과 기록을 이름으로 가립니다. 이름이 겹치면 뒤 조건의 정책이 앞 조건을
        덮어써서 기준선이 후보 정책으로 돕니다.

        Raises:
            ValueError: 같은 이름의 조건이 둘 이상입니다.
        """
        names = [condition.name for condition in self.conditions]
        if repeated := sorted({name for name in names if names.count(name) > 1}):
            raise ValueError(f"조건 이름이 겹칩니다: {', '.join(repeated)}")
        return self

    @model_validator(mode="after")
    def require_what_the_kind_needs(self) -> "Experiment":
        """유형이 요구하는 것을 확인합니다.

        Raises:
            ValueError: 비교가 아닌데 기준선 결과를 가리키거나, 비교인데 비교할 상대나 판정 기준이
                없거나, 기준선 결과를 가리키면서 조건이 하나가 아닙니다.
        """
        if self.kind is not Kind.COMPARISON:
            if self.baseline is not None:
                raise ValueError(
                    "기준선 결과는 비교 실험만 가리킵니다. 판정 기준을 적는 유형입니다"
                )
            return self
        if self.baseline is None and len(self.conditions) < 2:
            raise ValueError(
                "비교 실험은 조건이 둘 이상이거나 기준선 결과를 가리켜야 합니다. 비교할 상대가 없습니다"
            )
        if self.baseline is not None and len(self.conditions) != 1:
            raise ValueError(
                "기준선 결과를 가리키는 비교는 조건 하나만 돌립니다. 기준선 조건을 다시 부르지 않습니다"
            )
        if self.criteria is None:
            raise ValueError("비교 실험은 판정 기준을 결과 보기 전에 적어야 합니다")
        return self

    @model_validator(mode="after")
    def require_summary_loss_baseline(self) -> "Experiment":
        """요약 손실만 병합 전 분석 결과와 자리를 건너 비교합니다."""
        if self.workflow is not Workflow.SUMMARY_LOSS:
            if self.baseline is not None and self.baseline.lane is not self.workflow:
                raise ValueError("기준선 결과는 후보와 같은 자리여야 합니다")
            return self
        if self.kind is not Kind.COMPARISON or self.baseline is None:
            raise ValueError("요약 손실은 기준선 결과를 가리키는 비교 실험이어야 합니다")
        if self.baseline.lane is not Workflow.ANALYSIS:
            raise ValueError("요약 손실의 기준선 자리는 analysis 여야 합니다")
        return self

    @model_validator(mode="after")
    def require_reason_for_changed_bands(self) -> "Experiment":
        """초기값이 아닌 구간을 고르면 이유가 있는지 확인합니다.

        Raises:
            ValueError: 구간을 바꿨는데 이유가 없습니다.
        """
        if self.bands != INITIAL_BANDS and not self.bands_reason:
            raise ValueError(
                f"초기값이 아닌 구간({self.bands})을 쓰려면 bands_reason 을 적어야 합니다"
            )
        return self

    @model_validator(mode="after")
    def require_complete_candidate_declaration(self) -> "Experiment":
        fields = (self.candidate_bundle, self.design_review, self.experimental_lane, self.phase)
        if not any(fields):
            if self.holdout is not HoldoutPart.NONE:
                raise ValueError("holdout은 candidate bundle 실행에만 씁니다")
            return self
        if not all(fields):
            raise ValueError(
                "candidate_bundle, design_review, experimental_lane, phase를 모두 적어야 합니다"
            )
        if self.holdout is HoldoutPart.NONE and self.comparison_identity is not None:
            raise ValueError("comparison_identity는 candidate holdout 실행에만 씁니다")
        return self


def load_experiment(path: Path) -> Experiment:
    """정의 yaml 을 읽습니다."""
    return Experiment.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
