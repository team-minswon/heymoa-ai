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

__all__ = [
    "INITIAL_BANDS",
    "Condition",
    "Variable",
    "Kind",
    "Criteria",
    "Experiment",
    "Workflow",
    "load_experiment",
]

MINIMUM_SAMPLES = 100
"""게이트 표본 하한입니다. 이 아래로는 통과·미통과를 선언하지 않습니다."""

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
    """비교입니다. 조건이 둘 이상이고 판정 기준을 결과 보기 전에 적습니다."""


class Workflow(StrEnum):
    """무엇을 재는 실험인가입니다. 자리마다 입력과 채점이 다릅니다."""

    ANALYSIS = "analysis"
    CHAT = "chat"
    LIVE = "live"


class Variable(StrEnum):
    """무엇을 흔드는가입니다. **한 실험에 하나입니다.**

    둘을 같이 바꾸면 어느 쪽이 효과를 냈는지 그 실험이 답하지 못합니다.
    """

    PROMPT = "prompt"
    MODEL = "model"
    INPUT = "input"
    BUDGET = "budget"


class Condition(BaseModel):
    """비교할 조건 하나입니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1)
    overrides: dict[str, Any] = Field(default_factory=dict)
    """배포 정책에서 덮어쓸 값입니다. 비면 배포 그대로이고 그것이 기준선입니다."""


class Criteria(BaseModel):
    """판정 기준입니다. 실험을 띄우기 전에 채웁니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    question: str = Field(min_length=1)
    metric: str = Field(min_length=1)
    unit: str = Field(min_length=1, description="지표를 세는 자연 단위입니다")
    decision: str = Field(min_length=1, description="어떤 값이면 무엇으로 판정하는가입니다")
    n_min: int = Field(ge=MINIMUM_SAMPLES)

    measurable: bool = Field(description="띄우기 전에 주 지표를 잴 수 있는지 확인했나입니다")
    baseline_measured: bool = Field(description="기준선을 실측했나입니다")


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
            ValueError: 비교인데 조건이 하나이거나 판정 기준이 없습니다.
        """
        if self.kind is not Kind.COMPARISON:
            return self
        if len(self.conditions) < 2:
            raise ValueError("비교 실험은 조건이 둘 이상이어야 합니다. 비교할 상대가 없습니다")
        if self.criteria is None:
            raise ValueError("비교 실험은 판정 기준을 결과 보기 전에 적어야 합니다")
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


def load_experiment(path: Path) -> Experiment:
    """정의 yaml 을 읽습니다."""
    return Experiment.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
