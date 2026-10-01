from pydantic import BaseModel, ConfigDict, Field

from heymoa.application.dto.knowledge_graph import MAX_FRONTIER
from heymoa.application.dto.project_knowledge import MAX_PAGE_SIZE

__all__ = ["KnowledgeGraphPolicy"]


class KnowledgeGraphPolicy(BaseModel):
    """다단계 읽기 한 번에 주는 예산입니다.

    합성 사례로 검증한 초기값이고 운영 최적값이 아닙니다. 어느 하나에 닿으면 읽은 것까지를
    부분 결과로 돌려주고 읽지 못한 frontier 를 남깁니다.
    """

    model_config = ConfigDict(frozen=True)

    max_depth: int = Field(gt=0)
    """시작 항목에서 몇 단계까지 확장하나입니다. 넘게 요청해도 여기까지만 읽고
    `DEPTH_LIMIT` 으로 돌려줍니다. 거절하지 않는 이유는 그 왕복이 사용자 대기로 가기 때문입니다."""

    max_items: int = Field(gt=0)
    max_relations: int = Field(gt=0)

    max_reads: int = Field(gt=0)
    """서버 조회 횟수의 상한입니다. 읽기 하나가 한 번이고, 잘려서 갈라 다시 읽는 것도 셉니다."""

    page_limit: int = Field(gt=0, le=MAX_PAGE_SIZE)
    """한 홉 읽기 하나에 서버에 시키는 관계 상한(`limit`)입니다. 넘치면 서버가 잘라 알리고 코어가
    frontier 를 갈라 다시 읽습니다. 계약 상한을 넘게 적으면 기동이 막힙니다."""

    max_frontier: int = Field(gt=0, le=MAX_FRONTIER)
    """한 읽기에 싣는 frontier 항목 수 상한입니다. 한 단계 frontier 를 이 크기 이하의 조각으로
    나눠 읽습니다. 서버 설정 상한을 넘게 적으면 기동이 막힙니다 — 넘기면 넓은 단계마다 서버가
    400 으로 거절합니다."""

    max_evidence_characters: int = Field(gt=0)
    """선택한 경로의 근거 본문을 문맥에 실을 때의 문자 상한입니다."""

    timeout_seconds: float = Field(gt=0)
    """탐색 전체의 시간 상한입니다. **읽기 사이에만 봅니다** — 진행 중인 조회는 끊지 않고
    그쪽 HTTP timeout 이 자릅니다. 그래서 한 조회 시간만큼은 넘을 수 있습니다."""
