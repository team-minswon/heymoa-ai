"""실시간 자리가 배치마다 낸 변경을 쌓는 메모리 원장입니다. 적용 규칙은 이 파일 하나입니다.

명제 적용 규칙의 정본은 heymoa-server 의
`origin/pro-34/회의-결과-확정과-프로젝트-연결` 브랜치이고 여기는 그것을 옮겨 적은 것입니다.
옮긴 근거는 둘로 갈립니다.

- 계약이 정한 것: CREATE 는 첫 판, AMEND·CORRECT·RETRACT 는 대상의 다음 판, RESOLVE 는 닫힌 질문의
  다음 판과 답마다 첫 판을 만들고 REAFFIRM 은 판을 만들지 않습니다(`ProposalChangesResponse` 의 `revisions`·
  `addedCitationsRevision`). 대상이 원장의 열린 현재 판이 아니면 run 전체를 거절합니다(`expectedTargetRevision`)
- 계약에 설명이 없어 위 서버 브랜치 구현을 따른 것: 낳은 위치는 배치 안 인용 sequence 의 최솟값(없으면 배치 시작),
  마지막 근거 위치는 모든 판에 붙은 인용 sequence 의 최댓값(없으면 낳은 위치)이고 역할을 가리지 않습니다.
  의미 고침 횟수는 판 번호에서 셉니다. 한 run 이 같은 대상을 두 번 겨냥하면 거절합니다

**근사로 남는 것**이 있어 기록 행의 `ledger.approximate` 가 그 사실을 싣습니다.

- 대상 검사 말고는 서버의 거절 검증을 다시 하지 않습니다. 인용 역할·위치·중복, 본문 길이, RESOLVE 답의 수와
  종류는 파생(`derive_changes`)이 이미 봤다고 믿습니다. 서버가 거절할 run 을 여기서는 적용할 수 있습니다
- 명제 id 는 서버가 매기는 값 대신 회의와 세운 순서로 정해지는 값이고, 명제 순서도 세운 순서입니다
- 본문을 서버처럼 NFC 로 정규화해 저장하지 않습니다

그래서 끝 상태 대조(`benchmarks.live.checks`)는 원장에서 읽은 판정을 판정자 몫으로 표시합니다.
오류·명제·원장은 적용 규칙이 바뀔 때 함께 바뀌어 한 파일에 둡니다.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace

from benchmarks.datasets.restore import segment_id_of
from heymoa.application.dto.live import ChangeDto, CitationDto, ProposalDto
from heymoa.application.dto.meeting_analysis.input import (
    MeetingProposalDto,
    OriginalCitationDto,
    ProposalReferenceDto,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.proposals.change import Operation
from heymoa.domain.value_objects.proposals.proposal import CloseReason, ProposalKind, ProposalStatus

__all__ = ["LedgerConflictError", "LedgerProposal", "ProposalLedger"]


class LedgerConflictError(ValueError):
    """서버라면 run 을 거절했을 변경입니다. 그 배치는 원장에 들어가지 않습니다."""


@dataclass(frozen=True, slots=True)
class LedgerProposal:
    """원장이 쌓은 명제 하나의 현재 판입니다. 서버 스냅숏의 명제 head 가 싣는 것을 듭니다."""

    id: Tsid
    revision: int
    kind: ProposalKind
    content: str
    close_reason: CloseReason | None
    """닫힌 사유입니다. `None` 이면 열려 있습니다."""
    created_sequence: int
    last_cited_sequence: int | None
    """모든 판에 붙은 인용 중 가장 늦은 sequence 입니다. 인용이 없으면 `None` 입니다."""
    citations: tuple[OriginalCitationDto, ...]
    """회의 뒤 분석에 넘길 때 쓰는 모든 판의 인용입니다."""
    resolves: ProposalReferenceDto | None = None
    """RESOLVE가 만든 답이면 닫힌 질문의 판입니다."""

    @property
    def status(self) -> ProposalStatus:
        """열림·닫힘입니다. 닫힌 사유가 있으면 닫힌 것입니다."""
        return ProposalStatus.OPEN if self.close_reason is None else ProposalStatus.CLOSED

    @property
    def last_evidence_sequence(self) -> int:
        """마지막 근거 위치입니다. 인용이 없으면 낳은 위치입니다."""
        return (
            self.created_sequence if self.last_cited_sequence is None else self.last_cited_sequence
        )

    @property
    def semantic_revisions(self) -> int:
        """첫 판 뒤로 판이 오른 횟수입니다."""
        return self.revision - 1

    def to_proposal(self) -> ProposalDto:
        """분류기가 스냅숏에서 받는 명제 모양입니다."""
        return ProposalDto(
            id=self.id,
            revision=self.revision,
            kind=self.kind,
            content=self.content,
            closed=self.close_reason is not None,
            created_sequence=self.created_sequence,
            last_evidence_sequence=self.last_evidence_sequence,
        )

    def to_meeting_proposal(self) -> MeetingProposalDto:
        """누적한 현재 판을 회의 뒤 분석 입력으로 옮깁니다."""
        return MeetingProposalDto(
            ProposalReferenceDto(self.id, self.revision),
            self.kind,
            self.content,
            self.status,
            self.close_reason,
            self.citations,
            self.resolves,
        )

    def cite(self, citations: Sequence[CitationDto]) -> "LedgerProposal":
        """인용을 받아 마지막 근거 위치를 늦춥니다."""
        cited = _sequences(citations)
        if self.last_cited_sequence is not None:
            cited = (self.last_cited_sequence, *cited)
        original = tuple(
            OriginalCitationDto(item.utterance.segment_id, item.role) for item in citations
        )
        accumulated = tuple(dict.fromkeys((*self.citations, *original)))
        return replace(self, last_cited_sequence=max(cited, default=None), citations=accumulated)


class ProposalLedger:
    """회의마다 명제를 쌓습니다. 명제 순서는 세운 순서입니다."""

    def __init__(self) -> None:
        self._by_note: dict[Tsid, dict[Tsid, LedgerProposal]] = {}

    def proposals(self, note_id: Tsid) -> tuple[LedgerProposal, ...]:
        """닫힌 것까지 전부입니다. 기록과 최종 상태 대조가 씁니다."""
        return tuple(self._by_note.get(note_id, {}).values())

    def open_proposals(self, note_id: Tsid) -> tuple[LedgerProposal, ...]:
        """다음 스냅숏에 실을 명제입니다. 서버 스냅숏이 열린 명제 head 만 싣습니다."""
        return tuple(head for head in self.proposals(note_id) if head.status is ProposalStatus.OPEN)

    def apply_changes(
        self, note_id: Tsid, changes: Sequence[ChangeDto], *, from_sequence: int
    ) -> tuple[tuple[Tsid, ...], ...]:
        """배치 하나의 변경을 배열 순서대로 적용합니다. 하나라도 거절되면 아무것도 적용하지 않습니다.

        Args:
            from_sequence: 배치 시작입니다. 새로 세운 명제의 낳은 위치를 정합니다.

        Returns:
            변경마다 건드린 명제 id 입니다. CREATE 는 세운 명제, RESOLVE 는 질문과 답들, 나머지는 대상입니다.

        Raises:
            LedgerConflictError: 대상이 겹치거나 원장의 열린 현재 판이 아닙니다.
        """
        targets = [change.target.id for change in changes if change.target is not None]
        if len(targets) != len(set(targets)):
            raise LedgerConflictError("한 배치가 같은 명제를 두 번 겨냥했습니다")
        heads = dict(self._by_note.get(note_id, {}))
        touched = tuple(_apply(heads, note_id, change, from_sequence) for change in changes)
        self._by_note[note_id] = heads
        return touched


def _apply(
    heads: dict[Tsid, LedgerProposal], note_id: Tsid, change: ChangeDto, from_sequence: int
) -> tuple[Tsid, ...]:
    if change.operation is Operation.CREATE:
        if change.kind is None or change.content is None:
            raise LedgerConflictError("CREATE 에 종류나 내용이 없습니다")
        return (
            _create(heads, note_id, change.kind, change.content, change.citations, from_sequence),
        )
    target = _require_target(heads, change)
    if change.operation is Operation.RESOLVE:
        closed = _close(target, CloseReason.RESOLVED)
        heads[target.id] = closed
        answers = tuple(
            _create(
                heads,
                note_id,
                result.kind,
                result.content,
                result.citations,
                from_sequence,
                resolves=ProposalReferenceDto(closed.id, closed.revision),
            )
            for result in change.results
        )
        return (target.id, *answers)
    heads[target.id] = _apply_update(target, change).cite(change.citations)
    return (target.id,)


def _create(
    heads: dict[Tsid, LedgerProposal],
    note_id: Tsid,
    kind: ProposalKind,
    content: str,
    citations: Sequence[CitationDto],
    from_sequence: int,
    *,
    resolves: ProposalReferenceDto | None = None,
) -> Tsid:
    # 발화 식별자와 같은 해시로, 같은 회의를 다시 돌려도 같은 id 가 나오게 합니다.
    proposal_id = segment_id_of(f"{note_id}/proposal", len(heads) + 1)
    in_batch = (sequence for sequence in _sequences(citations) if sequence >= from_sequence)
    heads[proposal_id] = LedgerProposal(
        id=proposal_id,
        revision=1,
        kind=kind,
        content=content,
        close_reason=None,
        created_sequence=min(in_batch, default=from_sequence),
        last_cited_sequence=None,
        citations=(),
        resolves=resolves,
    ).cite(citations)
    return proposal_id


def _require_target(heads: dict[Tsid, LedgerProposal], change: ChangeDto) -> LedgerProposal:
    if change.target is None:
        raise LedgerConflictError(f"{change.operation} 에 대상이 없습니다")
    head = heads.get(change.target.id)
    if head is None or head.close_reason is not None or head.revision != change.target.revision:
        raise LedgerConflictError(
            f"{change.operation} 이 원장의 열린 현재 판을 겨냥하지 않았습니다"
        )
    return head


def _apply_update(head: LedgerProposal, change: ChangeDto) -> LedgerProposal:
    if change.operation is Operation.RETRACT:
        return _close(head, CloseReason.RETRACTED)
    if change.operation is Operation.REAFFIRM:
        return head
    if change.content is None:
        raise LedgerConflictError(f"{change.operation} 에 내용이 없습니다")
    return replace(head, revision=head.revision + 1, content=change.content)


def _close(head: LedgerProposal, reason: CloseReason) -> LedgerProposal:
    """닫기도 다음 판을 만듭니다."""
    return replace(head, revision=head.revision + 1, close_reason=reason)


def _sequences(citations: Sequence[CitationDto]) -> tuple[int, ...]:
    return tuple(citation.utterance.sequence for citation in citations)
