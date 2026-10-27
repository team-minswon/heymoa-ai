from dataclasses import dataclass

from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.language import Language
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = [
    "AgendaDto",
    "DueNoteDto",
    "ApplyStepDto",
    "LinkRunDto",
    "SettleStepDto",
    "NoteAgendasDto",
    "SettleAnswerDto",
    "SettleProposalDto",
    "SettleRequestDto",
    "SettledAgendaDto",
]


@dataclass(frozen=True, slots=True)
class AgendaDto:
    """노트의 안건 하나입니다. 명제를 묶는 스코프이고 server 의 안건 행 원소 하나입니다.

    이미 있는 안건은 `agenda_id`, 이번에 새로 생긴 안건은 요청 안 임시 참조 `ref` 를 갖습니다.
    """

    agenda_id: Tsid | None
    ref: str | None
    title: str
    completed: bool
    proposal_ids: tuple[Tsid, ...]

    def __post_init__(self) -> None:
        if (self.agenda_id is None) == (self.ref is None):
            raise ValueError("안건은 id 와 임시 참조 중 하나만 갖습니다")
        if not self.title.strip():
            raise ValueError("안건 제목이 비었습니다")
        if len(set(self.proposal_ids)) != len(self.proposal_ids):
            raise ValueError("한 안건에 같은 명제가 두 번 들었습니다")

    @property
    def key(self) -> Tsid | str:
        """이 안건을 가리키는 값입니다. 이어 쓰는 안건은 id, 새 안건은 임시 참조입니다."""
        return self.agenda_id if self.agenda_id is not None else str(self.ref)


@dataclass(frozen=True, slots=True)
class NoteAgendasDto:
    """노트의 안건 묶음 전체입니다. 목록에 없는 명제는 소속이 없습니다."""

    as_of_sequence: int | None
    """이 확정이 반영한 마지막 발화 sequence 입니다. 아직 확정한 적이 없으면 비어 있습니다."""
    agendas: tuple[AgendaDto, ...]

    def __post_init__(self) -> None:
        members = [p for a in self.agendas for p in a.proposal_ids]
        if len(set(members)) != len(members):
            raise ValueError("명제 하나는 최대 한 안건에만 속합니다")

    def agenda_of(self, proposal_id: Tsid) -> AgendaDto | None:
        """명제가 속한 안건입니다. 소속이 없으면 None 입니다."""
        return next((a for a in self.agendas if proposal_id in a.proposal_ids), None)


@dataclass(frozen=True, slots=True)
class SettleProposalDto:
    """확정에 넣는 명제 하나와 그 마지막 근거 발화입니다."""

    id: Tsid
    kind: ProposalKind
    content: str
    evidence_sequences: tuple[int, ...]
    speaker: str
    evidence_text: str
    """마지막 근거 발화의 본문입니다. 렌더가 길이를 자릅니다."""

    @property
    def last_sequence(self) -> int:
        return max(self.evidence_sequences)


@dataclass(frozen=True, slots=True)
class SettleRequestDto:
    """확정 호출 하나의 입력입니다. 모델은 명제를 `P1…`, 직전 안건을 `1…` 번호로 봅니다.

    `prior_titles` 는 출발점 안건이고, 번호는 1 부터 이 순서입니다. `prior_members` 는 보낸 명제 중
    출발점에서 소속이 있던 것의 (명제 id, 안건 번호)입니다. 새로 확정할 때는 사람이 적은 안건의 제목만
    싣고 소속은 비웁니다.
    """

    proposals: tuple[SettleProposalDto, ...]
    prior_titles: tuple[tuple[str, bool], ...]
    prior_members: tuple[tuple[Tsid, int], ...]
    transcript: tuple[tuple[int, str], ...] = ()
    """(sequence, 본문) 전사입니다. 회의 끝 마무리만 싣고, 실으면 명제의 근거 발화 대신 줄 번호만 봅니다."""
    language: Language = Language.KO


@dataclass(frozen=True, slots=True)
class SettledAgendaDto:
    """모델이 낸 안건 하나입니다. `number` 는 출발점 번호를 잇거나 새 번호입니다."""

    number: int
    title: str
    completed: bool


@dataclass(frozen=True, slots=True)
class SettleAnswerDto:
    """모델의 확정 답입니다. 소속은 보낸 명제에 대해서만 있고, 안건 번호가 없으면 소속 없음입니다."""

    agendas: tuple[SettledAgendaDto, ...]
    members: tuple[tuple[Tsid, int | None], ...]


@dataclass(frozen=True, slots=True)
class DueNoteDto:
    """안건이나 관계 중 하나라도 할 차례가 된 회의입니다."""

    note_id: Tsid
    processed_batches: int
    """지금까지 처리를 마친 묶음 수입니다. 확정이 끝나면 이 값을 반영한 수로 남깁니다."""
    watermark_sequence: int
    """처리를 마친 마지막 발화 sequence 입니다. 확정의 `as_of_sequence` 가 됩니다."""
    agenda_settled_batches: int = 0
    """안건 thread 가 마지막으로 반영한 묶음 수입니다."""
    relation_settled_batches: int = 0
    """관계 thread 가 마지막으로 반영한 묶음 수입니다."""
    ended: bool = False
    """회의 end 가 찍혔고 마지막 묶음까지 처리·색인됐습니다. 주기와 무관하게 남은 구간을 마무리합니다."""
    pending_endpoint_changes: int = 0
    """관계 thread 가 아직 반응하지 않은 끝점 변화 수입니다. 끝난 회의는 이것만 남아도 관계를 마무리합니다."""

    def is_agenda_due(self, every: int) -> bool:
        """안건 thread 를 돌릴 차례인가입니다. 끝난 회의는 늘 차례입니다 — 끝 마무리는 남은 묶음이 없어도 전사
        전체로 한 번 다시 확정합니다."""
        return self.ended or self._is_due(self.agenda_settled_batches, every)

    def is_relation_due(self, every: int) -> bool:
        if self.ended and self.pending_endpoint_changes:
            return True
        return self._is_due(self.relation_settled_batches, every)

    def _is_due(self, settled: int, every: int) -> bool:
        left = self.processed_batches - settled
        return left > 0 if self.ended else left >= every


@dataclass(frozen=True, slots=True)
class LinkRunDto:
    """회의 하나의 연결 thread 를 한 번 돌린 결과입니다."""

    resumed: bool
    """밀린 실행을 이어 돌렸으면 참입니다."""
    applied: bool
    """server 에 썼으면 참입니다. 빈 답·담당 잃음·거절·회의 끝이면 거짓입니다."""
    lost_claim: bool = False
    """적용 직전에 담당을 잃어 적용도 커서 전진도 하지 않았습니다. 넘겨받은 쪽이 같은 thread 를 이어 돌립니다."""
    consumed: str | None = None
    """다시 해도 같은 실패라 소비하고 넘어간 오류 종류입니다. 커서는 전진했습니다."""


@dataclass(frozen=True, slots=True)
class SettleStepDto:
    """안건 thread 확정 걸음의 결과입니다. 소비한 실패면 `agendas` 가 비고 오류 종류가 남습니다."""

    agendas: NoteAgendasDto | None
    consumed: str | None = None


@dataclass(frozen=True, slots=True)
class ApplyStepDto:
    """적용 걸음의 결과입니다. 소비한 실패면 `applied` 가 거짓이고 오류 종류가 남습니다."""

    applied: bool
    consumed: str | None = None
