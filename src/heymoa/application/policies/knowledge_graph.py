from pydantic import BaseModel, ConfigDict, Field

from heymoa.application.dto.knowledge_graph import MAX_FRONTIER
from heymoa.application.dto.project_knowledge import MAX_PAGE_SIZE

__all__ = ["KnowledgeGraphPolicy"]


class KnowledgeGraphPolicy(BaseModel):
    """다단계 읽기 한 번에 주는 예산입니다. 어느 하나에 닿으면 읽은 것까지 부분 결과로 돌려줍니다."""

    model_config = ConfigDict(frozen=True)

    max_depth: int = Field(gt=0)
    """시작 항목에서 확장하는 최대 단계 수입니다. 넘게 요청하면 여기까지만 읽고 `DEPTH_LIMIT` 으로 돌려줍니다."""

    max_items: int = Field(gt=0)
    max_relations: int = Field(gt=0)

    max_reads: int = Field(gt=0)
    """서버 조회 횟수의 상한입니다. 잘려서 나눠 다시 읽는 것도 셉니다."""

    page_limit: int = Field(gt=0, le=MAX_PAGE_SIZE)
    """한 홉 읽기에서 서버에 요청하는 관계 상한(`limit`)입니다."""

    max_frontier: int = Field(gt=0, le=MAX_FRONTIER)
    """한 읽기에 싣는 frontier 항목 수의 상한입니다."""

    max_evidence_characters: int = Field(gt=0)
    """선택한 경로의 근거 본문을 문맥에 실을 때의 문자 상한입니다."""

    timeout_seconds: float = Field(gt=0)
    """탐색 전체의 시간 상한(초)입니다. 읽기 사이에만 확인하므로 진행 중인 조회 하나만큼 넘을 수 있습니다."""
