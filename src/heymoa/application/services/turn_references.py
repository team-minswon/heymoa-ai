"""한 턴에서 모델이 번호로 가리키는 것들의 표입니다.

회의록·프로젝트·승인 항목·관계·근거는 TSID 로 옵니다. 모델에게는 실린 순서의 번호
(`N3`·`P1`·`K7`·`R2`·`E5`)로 보이고, 도구는 그 번호를 받아 여기서 id 로 되돌립니다. 번호는 턴 안에서
먼저 실린 순서이고 같은 것이 다시 실려도(목록과 검색 결과에 같은 회의록) 바뀌지 않습니다.

id 를 그대로 보이던 때는 모델이 13자 TSID 를 옮겨 적다 한 글자를 틀렸고, 그 실패는 서버의 404 로
한 왕복 뒤에야 드러났습니다. 실시간·분석 lane 이 번호로 답하게 한 것과 같은 이유입니다.
"""

from dataclasses import dataclass, field

from heymoa.application.dto.project_analysis.input import ApprovedReference
from heymoa.application.identifiers.ordinals import OrdinalTable
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["KnowledgeHandle", "TurnReferences"]


@dataclass(frozen=True, slots=True)
class KnowledgeHandle:
    """모델이 번호로 가리키는 승인 항목입니다. 도구가 서버에 다시 물을 때 필요한 것 전부입니다."""

    project_id: str
    approval_version: int
    reference: ApprovedReference


@dataclass(slots=True)
class TurnReferences:
    notes: OrdinalTable[str] = field(default_factory=lambda: OrdinalTable(prefix="N"))
    projects: OrdinalTable[str] = field(default_factory=lambda: OrdinalTable(prefix="P"))
    items: OrdinalTable[KnowledgeHandle] = field(default_factory=lambda: OrdinalTable(prefix="K"))
    relations: OrdinalTable[Tsid] = field(default_factory=lambda: OrdinalTable(prefix="R"))
    evidence: OrdinalTable[Tsid] = field(default_factory=lambda: OrdinalTable(prefix="E"))
