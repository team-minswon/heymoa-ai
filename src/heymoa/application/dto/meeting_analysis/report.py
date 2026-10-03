from dataclasses import dataclass
from typing import Literal

__all__ = ["TargetCollectionReportDto"]


@dataclass(frozen=True, slots=True)
class TargetCollectionReportDto:
    """프로젝트 대비가 도착 항목을 모은 한 번입니다. 문턱·후보 상한·다시 모으기 상한이 어떻게 작동했는지 봅니다.

    쌍은 이번 회의 명제 하나와 프로젝트 항목 하나입니다. 실패·취소면 쌍과 도착 항목의 수는 0 입니다.
    """

    proposals: int
    recollections: int = 0
    """서버의 현재 버전으로 다시 모은 횟수입니다."""
    elapsed_ms: float = 0.0
    """모으기를 시작해 보고를 낼 때까지의 시간입니다. 다시 모은 시도를 모두 포함합니다."""
    measured: int = 0
    """잰 쌍의 수입니다. 문턱을 넘은 비율의 분모입니다."""
    eligible: int = 0
    """어느 축으로든 문턱을 넘은 쌍의 수입니다."""
    candidates: int = 0
    """명제마다 후보 상한 안에서 고른 쌍의 수입니다."""
    targets: int = 0
    """후보에서 저장된 관계로 넓힌 뒤의 도착 항목 수입니다."""
    outcome: Literal["success", "failure", "cancelled"] = "success"
    error_type: str | None = None
