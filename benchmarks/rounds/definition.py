"""회차 하나가 무엇을 흔들고 무엇으로 판정하는지입니다.

**판정선을 결과 보기 전에 적습니다.** 돌려 보고 나서 기준을 고르면 그 회차는 무엇을 물었는지
말할 수 없게 됩니다. 사전등록 필드가 비면 띄우기 전에 막습니다.
"""

from enum import StrEnum
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field

from benchmarks.cassette.store import Mode

__all__ = ["Arm", "Axis", "Paid", "Prereg", "Round", "Workflow", "load_round"]

MINIMUM_SAMPLES = 100
"""게이트 표본 하한입니다. 이 아래로는 통과·미통과를 선언하지 않습니다."""


class Workflow(StrEnum):
    """무엇을 재는 회차인가입니다. 자리마다 입력과 채점이 다릅니다."""

    ANALYSIS = "analysis"
    LIVE = "live"


class Axis(StrEnum):
    """무엇을 흔드는가입니다. **한 회차에 하나입니다.**

    둘을 같이 흔들면 어느 쪽이 효과를 냈는지 그 회차가 답하지 못합니다.
    """

    PROMPT = "prompt"
    MODEL = "model"
    INPUT = "input"
    BUDGET = "budget"


class Arm(BaseModel):
    """비교할 조건 하나입니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1)
    overrides: dict[str, Any] = Field(default_factory=dict)
    """배포 정책에서 덮어쓸 값입니다. 비면 배포 그대로이고 그것이 기준선입니다."""


class Prereg(BaseModel):
    """사전등록입니다. 회차를 띄우기 전에 채웁니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    question: str = Field(min_length=1)
    metric: str = Field(min_length=1)
    unit: str = Field(min_length=1, description="지표를 세는 자연 단위입니다")
    decision: str = Field(min_length=1, description="어떤 값이면 무엇으로 판정하는가입니다")
    n_min: int = Field(ge=MINIMUM_SAMPLES)

    measurable: bool = Field(description="띄우기 전에 주 지표를 잴 수 있는지 확인했나입니다")
    baseline_measured: bool = Field(description="기준선을 실측했나입니다")


class Paid(BaseModel):
    """유료 실행 설정입니다. 꺼져 있으면 재생만 합니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    enabled: bool = False
    max_usd: str | None = None
    """이 회차가 쓸 수 있는 상한입니다. 문자열로 두어 부동소수 오차 없이 Decimal 로 읽습니다."""


class Round(BaseModel):
    """회차 정의 한 장입니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1, description="`vNNN-<slug>` 형태입니다")
    workflow: Workflow
    axis: Axis
    dataset: str = Field(min_length=1)
    mode: Mode = Mode.REPLAY
    arms: tuple[Arm, ...] = Field(min_length=2)
    """기준선과 후보입니다. **둘 미만이면 비교할 것이 없습니다.**"""

    prereg: Prereg
    paid: Paid = Paid()
    needs_index: bool = False
    """검색이나 선별이 판정 대상인가입니다. 참이면 벡터와 실물 인덱스가 필요합니다."""


def load_round(path: Path) -> Round:
    """정의 yaml 을 읽습니다."""
    return Round.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
