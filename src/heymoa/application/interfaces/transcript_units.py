from abc import ABC, abstractmethod
from dataclasses import dataclass

from heymoa.application.identifiers.tsid import Tsid

__all__ = ["BatchUnit", "TranscriptUnits"]


@dataclass(frozen=True, slots=True)
class BatchUnit:
    """실시간 cycle 이 명제를 뽑은 구간 하나입니다.

    `text` 는 정본이 아니라 구체화입니다 — sequence 범위와 `segment_ids` 로 언제든 server
    에서 다시 받아올 수 있습니다.
    """

    note_id: Tsid
    run_key: str
    from_sequence: int
    to_sequence: int
    segment_ids: tuple[Tsid, ...]
    text: str
    start_ms: int
    """이 구간 첫 발화의 회의 축 시각입니다. 검색 결과의 시각 표기가 이 값을 씁니다."""


class TranscriptUnits(ABC):
    @abstractmethod
    async def record_batch(self, unit: BatchUnit) -> bool:
        """배치 하나를 표준 단위로 남깁니다. **임베딩 없이 먼저 섭니다.**

        같은 구간을 두 번 적어도 행은 한 벌입니다 — apply 재전송이 실제로 그 경로입니다.
        임베딩은 뒤에서 채워지고, 그동안 표면형·식별자 축이 이 행을 씁니다.

        분석 커터가 이미 그 노트의 정본을 세웠으면 안 남기고 거짓을 돌려줍니다. 오류가
        아니라 사유라, 부르는 쪽이 기록 실패와 갈라 봐야 합니다.
        """
