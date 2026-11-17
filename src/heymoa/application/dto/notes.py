"""채팅 턴이 server 에서 당겨 온 노트와 명제입니다."""

from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from enum import StrEnum

from heymoa.domain.value_objects.proposals.proposal import CloseReason, ProposalKind, ProposalStatus

__all__ = [
    "MeetingStatus",
    "NoteBriefDto",
    "NoteProposalDto",
    "NoteProposalsDto",
    "NoteSnapshotDto",
    "NoteSummaryDto",
    "LineBudgetDto",
    "ProposalRevisionDto",
    "SpokenLineDto",
]


class MeetingStatus(StrEnum):
    NOT_STARTED = "NOT_STARTED"
    """아직 시작하지 않은 회의입니다."""

    IN_PROGRESS = "IN_PROGRESS"
    PAUSED = "PAUSED"
    ENDED = "ENDED"


@dataclass(frozen=True, slots=True)
class SpokenLineDto:
    text: str
    start_ms: int = 0
    speaker: str = ""
    """server 가 조회할 때 푼 이름입니다. 지정 전이면 「화자 A」, 화자 분리 전이면 빈 문자열입니다."""
    sequence: int = 0
    """전사 좌표입니다. 구간으로 연 줄에만 있고, 노트 전체로 온 줄은 0 입니다."""
    speaker_assigned: bool | None = None
    """사람이 화자를 지정했으면 참입니다. server 가 보내지 않으면 None 이고 지정 여부를 모릅니다."""


@dataclass(frozen=True, slots=True)
class NoteSummaryDto:
    overview: str = ""
    action_items: str = ""
    decisions: str = ""
    """server 가 `decisions` 로 보내는 절입니다."""


@dataclass(frozen=True, slots=True)
class NoteSnapshotDto:
    """이 턴 시점의 노트 하나입니다."""

    note_id: str
    title: str
    status: MeetingStatus
    lines: tuple[SpokenLineDto, ...] = ()
    summary: NoteSummaryDto | None = None
    """진행 중인 회의는 None 입니다. 빈 요약과 다릅니다."""


@dataclass(frozen=True, slots=True)
class LineBudgetDto:
    """전사 검색이 싣는 후보 줄의 양입니다. 값은 정책(`RenderingLimits`)에서 옵니다."""

    hits: int
    """질의를 합친 뒤 볼 조각 수입니다. 조각마다 후보 줄이 하나입니다."""

    line_chars: int
    """후보 줄 하나의 본문 길이 상한입니다. 넘으면 자릅니다."""

    chars: int
    """싣는 후보 줄(화자·본문)의 글자 수 합 상한입니다."""


@dataclass(frozen=True, slots=True)
class NoteBriefDto:
    """노트 목록의 한 줄입니다. 본문은 따로 읽습니다."""

    note_id: str
    title: str
    status: MeetingStatus
    project_id: str = ""
    project_title: str = ""

    created_at: str = ""
    has_summary: bool = False


@dataclass(frozen=True, slots=True)
class WorkspaceNotesDto:
    """한 워크스페이스의 노트 전부입니다. 여기 없는 노트는 읽을 수 없습니다."""

    workspace_id: str
    notes: tuple[NoteBriefDto, ...] = field(default_factory=tuple)

    def allows(self, note_id: str) -> bool:
        return any(note.note_id == note_id for note in self.notes)

    def within(self, project_ids: Collection[str]) -> "WorkspaceNotesDto":
        """스코프에 붙은 프로젝트의 노트로 좁힙니다. `project_ids` 가 비면 그대로 둡니다."""
        if not project_ids:
            return self
        wanted = frozenset(project_ids)
        return WorkspaceNotesDto(
            workspace_id=self.workspace_id,
            notes=tuple(note for note in self.notes if note.project_id in wanted),
        )

    def focused_on(self, project_ids: Collection[str]) -> "WorkspaceNotesDto":
        """선택한 프로젝트의 노트를 앞으로 옮깁니다. 나머지 노트도 버리지 않습니다."""
        wanted = frozenset(project_ids)
        return WorkspaceNotesDto(
            workspace_id=self.workspace_id,
            notes=tuple(sorted(self.notes, key=lambda note: note.project_id not in wanted)),
        )

    @property
    def note_ids(self) -> tuple[str, ...]:
        return tuple(note.note_id for note in self.notes)


@dataclass(frozen=True, slots=True)
class ProposalRevisionDto:
    """명제의 판 하나입니다. 판은 불변이라 같은 번호는 늘 같은 내용입니다."""

    revision: int
    kind: ProposalKind
    status: ProposalStatus
    close_reason: CloseReason | None
    content: str
    cited_sequences: tuple[int, ...] = ()
    """이 판이 인용한 발화의 전사 좌표입니다."""

    def __post_init__(self) -> None:
        if not self.status.accepts_close_reason(self.close_reason, self.kind):
            raise ValueError("명제 상태·종류와 닫힌 이유가 맞지 않습니다")


@dataclass(frozen=True, slots=True)
class NoteProposalDto:
    """명제 하나와 그 판 이력입니다. 마지막 판이 현재이고 앞의 판은 대체된 이력입니다."""

    proposal_id: str
    revisions: tuple[ProposalRevisionDto, ...]
    """판 번호 순입니다. 비지 않습니다."""

    def __post_init__(self) -> None:
        numbers = [each.revision for each in self.revisions]
        if not numbers or numbers != sorted(set(numbers)):
            raise ValueError("판 이력은 비지 않고 번호가 겹치지 않게 올라가야 합니다")

    @property
    def latest(self) -> ProposalRevisionDto:
        return self.revisions[-1]

    def cited_ranges(self, around: int) -> tuple[tuple[int, int], ...]:
        """판마다 인용한 발화를 앞뒤로 `around` 줄씩 넓힌 구간을 만듭니다. 겹치거나 맞닿은 구간은 합칩니다."""
        cited = sorted({at for each in self.revisions for at in each.cited_sequences})
        merged: list[tuple[int, int]] = []
        for at in cited:
            first, last = max(1, at - around), at + around
            if merged and first <= merged[-1][1] + 1:
                merged[-1] = (merged[-1][0], max(merged[-1][1], last))
            else:
                merged.append((first, last))
        return tuple(merged)


@dataclass(frozen=True, slots=True)
class NoteProposalsDto:
    """회의 하나의 명제 전부입니다. 실시간 lane 이 돌지 않은 회의는 비어 있습니다."""

    note_id: str
    proposals: tuple[NoteProposalDto, ...] = ()
    """명제가 처음 생긴 순서입니다."""

    @classmethod
    def from_revisions(
        cls, note_id: str, revisions: Iterable[tuple[str, ProposalRevisionDto]]
    ) -> "NoteProposalsDto":
        """피드 순서로 온 `(명제 id, 판)` 을 명제별 이력으로 접습니다.

        Raises:
            ValueError: 같은 명제의 같은 판이 다른 내용으로 두 번 오면 던집니다.
        """
        folded: dict[str, dict[int, ProposalRevisionDto]] = {}
        for proposal_id, revision in revisions:
            seen = folded.setdefault(proposal_id, {})
            if seen.get(revision.revision, revision) != revision:
                raise ValueError(f"같은 판이 다른 내용으로 왔습니다: {revision.revision}판")
            seen[revision.revision] = revision
        return cls(
            note_id,
            tuple(
                NoteProposalDto(proposal_id, tuple(seen[number] for number in sorted(seen)))
                for proposal_id, seen in folded.items()
            ),
        )

    def find(self, proposal_id: str) -> NoteProposalDto | None:
        return next((each for each in self.proposals if each.proposal_id == proposal_id), None)
