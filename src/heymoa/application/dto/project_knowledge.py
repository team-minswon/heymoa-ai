from dataclasses import dataclass
from enum import StrEnum

from heymoa.application.dto.project_analysis.input import (
    ApprovedEvidenceDto,
    ApprovedItemDto,
    ApprovedRelationDto,
)
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.domain.entities.chat import ChatTurn
from heymoa.domain.value_objects.proposal import ProposalKind

# APP-462의 한 번 읽기 계약 상한입니다.
MAX_PAGE_SIZE = 100


@dataclass(frozen=True, slots=True)
class KnowledgePageDto:
    after: Tsid | None = None
    limit: int = 50

    def __post_init__(self) -> None:
        if not 1 <= self.limit <= MAX_PAGE_SIZE:
            raise ValueError("지식 읽기 크기는 1~100이어야 합니다")


@dataclass(frozen=True, slots=True)
class KnowledgeItemsReadDto:
    project_id: Tsid
    approval_version: int | None
    page: KnowledgePageDto
    kind: ProposalKind | None = None
    """이 종류만 읽습니다. kind 를 모르는 옛 서버는 섞인 목록을 주므로 받는 쪽이 한 번 더 거릅니다."""

    def __post_init__(self) -> None:
        _require_version(self.approval_version, (self.page,))


@dataclass(frozen=True, slots=True)
class KnowledgeItemReadDto:
    project_id: Tsid
    item_id: Tsid
    approval_version: int | None
    relations: KnowledgePageDto | None
    evidence: KnowledgePageDto | None

    def __post_init__(self) -> None:
        _require_version(self.approval_version, (self.relations, self.evidence))


@dataclass(frozen=True, slots=True)
class KnowledgeChangesReadDto:
    """`since` 승인 버전 뒤로 바뀐 항목을 읽어 달라는 요청입니다. `cursor` 는 앞 응답이 준 이어 읽을 자리입니다."""

    project_id: Tsid
    since: int
    cursor: str | None = None

    def __post_init__(self) -> None:
        require_approval_version(self.since)


@dataclass(frozen=True, slots=True)
class KnowledgeChangesDto:
    """`since` 뒤로 생기거나 바뀐 현재 항목, 끝난 항목 id, 응답 시점의 현재 승인 버전입니다.

    `cursor` 가 있으면 이어 읽을 것이 남았습니다.
    """

    approval_version: int
    items: tuple[ApprovedItemDto, ...]
    ended: tuple[Tsid, ...]
    cursor: str | None

    def __post_init__(self) -> None:
        require_approval_version(self.approval_version)
        changed = [item.reference.id for item in self.items]
        if not all(item.current for item in self.items):
            raise ValueError("바뀐 항목에 과거 항목이 섞였습니다")
        if len(set(changed)) != len(changed) or set(changed) & set(self.ended):
            raise ValueError("한 항목이 변경분에 두 번 왔습니다")


def require_approval_version(version: int) -> None:
    if version < 0:
        raise ValueError("승인 버전은 음수일 수 없습니다")


def _require_version(version: int | None, pages: tuple[KnowledgePageDto | None, ...]) -> None:
    if version is not None:
        require_approval_version(version)
    if version is None and any(page is not None and page.after is not None for page in pages):
        raise ValueError("지식 이어 읽기에는 최초 승인 버전이 필요합니다")


@dataclass(frozen=True, slots=True)
class KnowledgeReaderDto:
    """승인 지식을 읽는 주체입니다. 서버가 `requested_by` 로 워크스페이스 멤버인지 확인합니다."""

    workspace_id: Tsid
    requested_by: Tsid

    @classmethod
    def of_turn(cls, turn: ChatTurn) -> "KnowledgeReaderDto":
        """턴의 조회 주체입니다. 표시 이름이 아니라 사용자 id 를 싣습니다.

        Raises:
            ValueError: 사용자 id 가 비었거나 TSID 가 아닐 때. 부르는 쪽이 `INVALID_REQUEST` 로 옮깁니다.
        """
        return cls(parse_tsid(turn.workspace_id), parse_tsid(turn.requested_by_user_id))


@dataclass(frozen=True, slots=True)
class KnowledgeRelationDto:
    relation: ApprovedRelationDto
    current: bool


@dataclass(frozen=True, slots=True)
class KnowledgeEntriesDto[T]:
    items: tuple[T, ...]
    more: bool
    after: Tsid | None


@dataclass(frozen=True, slots=True)
class KnowledgeItemsDto:
    approval_version: int
    page: KnowledgeEntriesDto[ApprovedItemDto]


@dataclass(frozen=True, slots=True)
class KnowledgeItemDto:
    approval_version: int
    item: ApprovedItemDto
    relations: KnowledgeEntriesDto[KnowledgeRelationDto] | None
    evidence: KnowledgeEntriesDto[ApprovedEvidenceDto] | None


class KnowledgeReadFailure(StrEnum):
    """승인 지식을 읽지 못한 이유입니다. 도구 결과와 관측 라벨이 이 값을 그대로 씁니다."""

    ACCESS_DENIED = "ACCESS_DENIED"
    CONFLICT = "CONFLICT"
    GRAPH_TOO_LARGE = "GRAPH_TOO_LARGE"
    INPUT_TOO_LARGE = "INPUT_TOO_LARGE"
    INVALID_REQUEST = "INVALID_REQUEST"
    """요청을 만들 수 없는 것입니다. 서버에 닿기 전에 끝납니다 — 번호·페이지 인자, 그리고
    `requestedBy` 가 TSID 가 아닐 때(서버 채팅 접수는 표시 이름을 보냅니다, APP-563 논의)."""
    INVALID_RESPONSE = "INVALID_RESPONSE"
    ITEM_TOO_LARGE = "ITEM_TOO_LARGE"
    NOT_FOUND = "NOT_FOUND"
    PROJECT_NOT_SELECTED = "PROJECT_NOT_SELECTED"
    UNAUTHORIZED = "UNAUTHORIZED"
    """server 가 ai 의 요청 자체를 인증하지 못했습니다(401). 내부 토큰 설정 문제라, 읽는 사람이 멤버가 아닌
    `ACCESS_DENIED` 와 가릅니다 — 설정을 고치면 같은 요청이 성공합니다(APP-1462)."""
    UNAVAILABLE = "UNAVAILABLE"


class KnowledgeReadError(Exception):
    def __init__(self, code: KnowledgeReadFailure) -> None:
        self.code = code
        super().__init__(code)
