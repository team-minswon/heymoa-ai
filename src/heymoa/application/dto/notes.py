"""당겨 온 노트. 회의가 진행 중일 수 있어 끝 시각이 없고, 화자는 분리·지정 뒤에만 있습니다."""

from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from enum import StrEnum

from heymoa.domain.value_objects.proposal import CloseReason, ProposalKind, ProposalStatus

__all__ = [
    "MeetingStatus",
    "NoteBrief",
    "NoteProposal",
    "NoteProposals",
    "NoteSnapshot",
    "NoteSummary",
    "Passage",
    "PassageBudget",
    "ProposalRevision",
    "SpokenLine",
]


class MeetingStatus(StrEnum):
    NOT_STARTED = "NOT_STARTED"
    """아직 시작 안 한 회의입니다. 없으면 모르는 값이 `ENDED`로 접혀서 **시작 전 회의가 모델에게
    "끝난 회의"로 보입니다.** 스코프에 회의록을 여러 개 붙이면 그만큼 곱해집니다."""

    IN_PROGRESS = "IN_PROGRESS"
    PAUSED = "PAUSED"
    ENDED = "ENDED"


@dataclass(frozen=True, slots=True)
class SpokenLine:
    text: str
    start_ms: int = 0
    speaker: str = ""
    """server 가 조회 때 푼 이름입니다. 지정 전이면 「화자 A」, 화자 분리 전이면 빈 문자열입니다."""
    sequence: int = 0
    """전사 좌표입니다. 구간으로 연 줄에만 있고, 노트 컨텍스트로 통째로 온 줄은 0 입니다."""


@dataclass(frozen=True, slots=True)
class NoteSummary:
    overview: str = ""
    action_items: str = ""
    decisions: str = ""
    """server 가 `decisions` 로 보내는 절입니다. 예전에 `insights` 로 읽어서 **조용히 버려지고**
    모델이 보는 블록의 그 자리가 빈 채로 나갔습니다."""


@dataclass(frozen=True, slots=True)
class NoteSnapshot:
    """이 턴 시점의 노트 하나입니다. 다음 턴에는 다시 당깁니다."""

    note_id: str
    title: str
    status: MeetingStatus
    lines: tuple[SpokenLine, ...] = ()
    summary: NoteSummary | None = None
    """진행 중인 회의는 None입니다. 빈 요약과 다릅니다."""


@dataclass(frozen=True, slots=True)
class Passage:
    """회의 하나 안에서 찾은 대목입니다. 이어진 발화 몇 줄입니다."""

    lines: tuple[SpokenLine, ...]

    def __post_init__(self) -> None:
        if not self.lines:
            raise ValueError("빈 대목은 없습니다")


@dataclass(frozen=True, slots=True)
class PassageBudget:
    """대목을 얼마나 찾나입니다. 값은 정책(`RenderingLimits`)에서 옵니다."""

    hits: int
    """질의에 맞는 줄을 몇 개까지 고르나입니다."""

    around: int
    """고른 줄 앞뒤로 같이 싣는 줄 수입니다."""

    chars: int
    """대목에 실린 발화(화자·본문) 글자 합의 상한입니다."""


@dataclass(frozen=True, slots=True)
class NoteBrief:
    """목록의 한 줄입니다. 본문이 필요하면 따로 읽습니다."""

    note_id: str
    title: str
    status: MeetingStatus
    project_id: str = ""
    project_title: str = ""
    """`project_ids` 스코프가 이 값으로 목록을 거릅니다. 프로젝트 전용 조회를 만들지 않는 이유입니다."""

    created_at: str = ""
    has_summary: bool = False


@dataclass(frozen=True, slots=True)
class WorkspaceNotes:
    """한 워크스페이스의 노트 전부입니다. 여기 없는 노트는 읽을 수 없습니다."""

    workspace_id: str
    notes: tuple[NoteBrief, ...] = field(default_factory=tuple)

    def allows(self, note_id: str) -> bool:
        return any(note.note_id == note_id for note in self.notes)

    def within(self, project_ids: Collection[str]) -> "WorkspaceNotes":
        """스코프에 붙은 프로젝트로 좁힙니다. **경계 판정이 아니라 좁히기입니다** —
        남의 것인지는 server 가 이미 봤고, 여기서는 무엇을 볼지만 정합니다.

        빈 목록이면 그대로 둡니다. 프로젝트를 안 붙인 것과 "아무것도 안 보이는 것"은 다릅니다.
        """
        if not project_ids:
            return self
        wanted = frozenset(project_ids)
        return WorkspaceNotes(
            workspace_id=self.workspace_id,
            notes=tuple(note for note in self.notes if note.project_id in wanted),
        )

    def focused_on(self, project_ids: Collection[str]) -> "WorkspaceNotes":
        """선택 프로젝트의 노트를 앞으로 옮깁니다. 나머지도 버리지 않습니다 — 목록에서 빠진
        노트를 모델이 「없다」로 읽었습니다."""
        wanted = frozenset(project_ids)
        return WorkspaceNotes(
            workspace_id=self.workspace_id,
            notes=tuple(sorted(self.notes, key=lambda note: note.project_id not in wanted)),
        )

    @property
    def note_ids(self) -> tuple[str, ...]:
        return tuple(note.note_id for note in self.notes)


@dataclass(frozen=True, slots=True)
class ProposalRevision:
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
class NoteProposal:
    """명제 하나와 그 판 이력입니다. 마지막 판이 지금 기준이고, 앞의 판은 대체된 이력입니다."""

    proposal_id: str
    revisions: tuple[ProposalRevision, ...]
    """판 번호 순입니다. 비지 않습니다."""

    def __post_init__(self) -> None:
        numbers = [each.revision for each in self.revisions]
        if not numbers or numbers != sorted(set(numbers)):
            raise ValueError("판 이력은 비지 않고 번호가 겹치지 않게 올라가야 합니다")

    @property
    def latest(self) -> ProposalRevision:
        return self.revisions[-1]

    def cited_ranges(self, around: int) -> tuple[tuple[int, int], ...]:
        """판마다 인용한 발화를 앞뒤 `around` 줄씩 넓힌 구간입니다. 겹치거나 맞닿으면 합칩니다."""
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
class NoteProposals:
    """회의 하나의 명제 전부입니다. 실시간 lane 이 안 돈 회의는 비어 있습니다."""

    note_id: str
    proposals: tuple[NoteProposal, ...] = ()
    """처음 선 순서입니다."""

    @classmethod
    def from_revisions(
        cls, note_id: str, revisions: Iterable[tuple[str, ProposalRevision]]
    ) -> "NoteProposals":
        """피드 순서로 온 `(명제 id, 판)` 을 명제별 이력으로 접습니다.

        Raises:
            ValueError: 같은 명제의 같은 판이 다른 내용으로 두 번 왔을 때.
        """
        folded: dict[str, dict[int, ProposalRevision]] = {}
        for proposal_id, revision in revisions:
            seen = folded.setdefault(proposal_id, {})
            if seen.get(revision.revision, revision) != revision:
                raise ValueError(f"같은 판이 다른 내용으로 왔습니다: {revision.revision}판")
            seen[revision.revision] = revision
        return cls(
            note_id,
            tuple(
                NoteProposal(proposal_id, tuple(seen[number] for number in sorted(seen)))
                for proposal_id, seen in folded.items()
            ),
        )

    def find(self, proposal_id: str) -> NoteProposal | None:
        return next((each for each in self.proposals if each.proposal_id == proposal_id), None)
