from dataclasses import dataclass

from heymoa.application.dto.project_analysis.input import (
    ApprovedEvidence,
    ApprovedItem,
    ApprovedRelation,
)
from heymoa.application.identifiers.tsid import Tsid

# APP-462의 한 번 읽기 계약 상한입니다.
_MAX_PAGE_SIZE = 100


@dataclass(frozen=True, slots=True)
class KnowledgePage:
    after: Tsid | None = None
    limit: int = 50

    def __post_init__(self) -> None:
        if not 1 <= self.limit <= _MAX_PAGE_SIZE:
            raise ValueError("지식 읽기 크기는 1~100이어야 합니다")


@dataclass(frozen=True, slots=True)
class KnowledgeItemsRead:
    project_id: Tsid
    approval_version: int | None = None
    page: KnowledgePage = KnowledgePage()

    def __post_init__(self) -> None:
        _require_version(self.approval_version, (self.page,))


@dataclass(frozen=True, slots=True)
class KnowledgeItemRead:
    project_id: Tsid
    item_id: Tsid
    approval_version: int | None = None
    relations: KnowledgePage | None = KnowledgePage()
    evidence: KnowledgePage | None = KnowledgePage()

    def __post_init__(self) -> None:
        _require_version(self.approval_version, (self.relations, self.evidence))


def _require_version(version: int | None, pages: tuple[KnowledgePage | None, ...]) -> None:
    if version is not None and version < 0:
        raise ValueError("승인 버전은 음수일 수 없습니다")
    if version is None and any(page is not None and page.after is not None for page in pages):
        raise ValueError("지식 이어 읽기에는 최초 승인 버전이 필요합니다")


@dataclass(frozen=True, slots=True)
class KnowledgeReader:
    workspace_id: Tsid
    requested_by: Tsid


@dataclass(frozen=True, slots=True)
class KnowledgeRelation:
    relation: ApprovedRelation
    current: bool


@dataclass(frozen=True, slots=True)
class KnowledgeEntries[T]:
    items: tuple[T, ...]
    more: bool
    after: Tsid | None


@dataclass(frozen=True, slots=True)
class KnowledgeItems:
    approval_version: int
    page: KnowledgeEntries[ApprovedItem]


@dataclass(frozen=True, slots=True)
class KnowledgeItem:
    approval_version: int
    item: ApprovedItem
    relations: KnowledgeEntries[KnowledgeRelation] | None
    evidence: KnowledgeEntries[ApprovedEvidence] | None


class KnowledgeReadError(Exception):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)
