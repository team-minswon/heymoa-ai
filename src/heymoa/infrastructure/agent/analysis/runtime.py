"""분석 한 번의 실행 맥락. 요청마다 바뀌는 것이 여기로 옵니다.

그래프는 기동 때 한 번 컴파일되니, 노드 클로저에 담으면 실행끼리 섞입니다.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field

from heymoa.application.identifiers.ordinals import OrdinalTable
from heymoa.domain.entities.analysis import SourceCandidate
from heymoa.domain.value_objects.speaker_state import SpeakerState
from heymoa.infrastructure.observability import TurnMetrics

__all__ = ["AnalysisContext"]


@dataclass(frozen=True, slots=True)
class AnalysisContext:
    """실행마다 새로 만듭니다."""

    run_key: str
    """로그와 trace를 잇는 열쇠입니다."""

    metrics: TurnMetrics
    """노드가 지표에 닿는 길입니다. 수명은 `measure()`가 갖습니다."""

    attempts: dict[str, int] = field(default_factory=dict)
    """섹션 키 → 부른 횟수. 안 세면 재시도가 늘어도 예산만 조용히 넘깁니다."""

    speaker_state: SpeakerState = SpeakerState.NONE
    """전사에 화자 정보가 얼마나 실렸나. 담당자를 뽑아도 되는지가 여기서 갈립니다.

    상태가 아니라 여기 싣는 이유는 `segments`와 같습니다 — 노드가 읽기만 하고 실행마다
    다릅니다.
    """

    segments: OrdinalTable[str] = field(default_factory=OrdinalTable)
    """전사 줄 번호 → 세그먼트 id. 모델이 답한 번호를 근거로 되돌리는 표입니다.

    상태가 아니라 여기 싣습니다. 노드가 쓰기만 하는 칸이라 `AnalysisState`에 자리가 없고,
    실행마다 달라서 노드 클로저에도 담을 수 없습니다.
    """

    segment_texts: Mapping[str, str] = field(default_factory=dict)
    """세그먼트 id → 그 줄의 본문. 모델이 댄 근거가 항목을 실제로 받치는지 대조하는 표입니다.
    비어 있으면 대조하지 않습니다."""

    candidates: OrdinalTable[SourceCandidate] = field(default_factory=OrdinalTable)
    """원장 후보 번호 → 그 후보의 열쇠. 모델이 답한 번호를 채택 출처로 되돌리는 표입니다.

    `segments`와 같은 자리에 같은 이유로 있습니다. 원장이 안 왔으면 비어 있고, 그때
    모델이 번호를 답해도 되돌릴 것이 없어 전부 버려집니다.
    """
