from dataclasses import dataclass

from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["ProposalDto"]


@dataclass(frozen=True, slots=True)
class ProposalDto:
    """회의에서 뽑아낸, 뒤에 다시 쓸 문장 하나입니다. 서버 원장의 현재 판입니다.

    서버 계약이 같이 실어 오는 ordinal·close_reason 은 여기 없습니다. 모델과 비교가 쓰는
    것만 둡니다. 계약 필드는 어댑터가 자기 안에서 씁니다.
    """

    id: Tsid
    revision: int
    """몇 번째 판인가입니다. 변경을 보낼 때 이 판을 대상으로 지목해야 서버가 다른 판 위에
    적용하지 않습니다. 스냅샷과 변경 사이에 어댑터가 따로 기억할 것이 없게 여기 둡니다."""
    kind: ProposalKind
    content: str
    closed: bool
    created_sequence: int
    """이 명제를 낳은 구간의 시작입니다."""
    last_evidence_sequence: int
    """가장 늦은 근거 발화의 sequence 입니다. 식별자 축이 지금 구간과의 거리를 잽니다."""
