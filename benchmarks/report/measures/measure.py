"""지표 하나의 값과, 실행 폴더 하나에서 센 지표 묶음입니다. 늘 같이 가져가서 한 파일에 둡니다."""

from dataclasses import dataclass
from typing import Any

__all__ = ["Measure", "Measured", "is_short", "ratio"]


@dataclass(frozen=True, slots=True)
class Measure:
    """지표 하나의 값입니다."""

    name: str
    layer: int
    unit: str
    value: float | None
    """셀 수 없으면 해당 없음이고, 그 사유가 `reason` 에 있습니다."""

    valid: int
    """분모에 든 단위 수입니다."""

    missing: int
    """결측으로 뺀 단위 수입니다."""

    reason: str = ""
    samples: int | None = None
    """표본 하한을 잴 관측 수입니다. 분모가 관측이 아닌 지표(토큰 비율)만 따로 적고, 비면 `valid` 를 씁니다."""

    excluded: int = 0
    """분모에서 뺐지만 결측은 아닌 단위 수입니다(해당 없음·기준 오류). 결측과 따로 셉니다."""


@dataclass(frozen=True, slots=True)
class Measured:
    """실행 폴더 하나에서 센 것 전부입니다."""

    folder: str
    run: str
    workflow: str
    dataset: str
    mode: str
    language: str
    bands: str
    """정의가 사전등록한 구간 파일 이름입니다."""

    bands_reason: str | None
    verification: str
    """판정자 검증 상태입니다. 검증됨·부분 검증·미검증·검증 안 함 중 하나입니다."""

    judge_check: dict[str, Any] | None
    """`verification.json` 그대로입니다. 보고서가 잡음 바닥·앵커·주입별 반응을 여기서 옮깁니다."""

    measures: tuple[Measure, ...]


def is_short(measure: Measure, minimum_samples: int) -> bool:
    """표본 하한 아래인가입니다. 그 값은 후보 판정에 쓰지 않습니다."""
    observed = measure.valid if measure.samples is None else measure.samples
    return measure.value is not None and observed < minimum_samples


def ratio(part: int | float, whole: int | float) -> float | None:
    """분모가 0 이면 해당 없음입니다. 0 으로 채우면 안 잰 것이 잘한 것처럼 보입니다."""
    return float(part) / float(whole) if whole else None
