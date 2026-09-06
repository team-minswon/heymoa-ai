"""회의 중에 쌓인 후보 원장을 분석 요청에서 읽는 모양입니다.

**보조 입력이라 없어도 분석이 돕니다.** 필수로 두면 이 필드를 안 보내는 server 요청이
전부 400 이 되고, 그 400 은 재시도 없이 그 회의의 요약을 마감합니다.
"""

from enum import Enum
from typing import Annotated

from pydantic import Field, WithJsonSchema

from heymoa.domain.entities.ledger import CandidateLedger, LedgerCandidate, LedgerEvidence
from heymoa.domain.value_objects.change import CitationRole
from heymoa.domain.value_objects.proposal import CloseReason, ProposalKind, ProposalStatus
from heymoa.presentation.schemas.base import Id, LedgerContent, Revision, Wire

__all__ = [
    "CANDIDATE_REQUIRED",
    "EVIDENCE_REQUIRED",
    "LEDGER_REQUIRED",
    "CandidateLedgerIn",
    "LedgerCandidateIn",
    "LedgerEvidenceIn",
]


LEDGER_REQUIRED = frozenset({"snapshot_key", "candidates"})
CANDIDATE_REQUIRED = frozenset(
    {
        "candidate_id",
        "revision",
        "kind",
        "status",
        "close_reason",
        "content",
        "evidence_links",
        "created_sequence",
        "last_evidence_sequence",
        "ai_semantic_revision_count",
    }
)
EVIDENCE_REQUIRED = frozenset({"segment_id", "sequence", "role"})
"""계약이 `required`로 정한 키입니다. **없는 것과 `null`인 것은 다릅니다** — 앞은 보낸 쪽이
계약을 안 지킨 것이고, 뒤는 계약이 허용한 값입니다.
"""


def _declared(enum: type[Enum]) -> WithJsonSchema:
    """발행 스키마는 계약대로 enum 이고, 런타임은 문자열을 그대로 받습니다.

    **enum 을 런타임 타입으로 두면 격리가 작동하지 않습니다.** server 가 `kind` 를 하나 늘리면
    Pydantic 이 요청 전체를 거절하고, 그 400 은 전사만으로 했어야 할 분석까지 재시도 없이
    마감시킵니다. 문자열로 받아 `to_domain()` 이 그 후보만 버리게 둡니다.
    """
    return WithJsonSchema({"type": "string", "enum": [member.value for member in enum]})


def _member[M: Enum](enum: type[M], value: str | None) -> M | None:
    """모르는 값은 `None` 입니다. **`null` 로 온 것과 구분은 부르는 쪽이 합니다.**"""
    try:
        return enum(value)
    except ValueError:
        return None


Kind = Annotated[str, _declared(ProposalKind)]
Status = Annotated[str, _declared(ProposalStatus)]
Closing = Annotated[str, _declared(CloseReason)]
Role = Annotated[str, _declared(CitationRole)]


def _absent(model: Wire, required: frozenset[str]) -> bool:
    """계약이 요구한 키가 payload에 **없는가.** 기본값으로 채워진 것은 온 것이 아닙니다."""
    return bool(required - model.model_fields_set)


class LedgerEvidenceIn(Wire):
    """후보가 나온 전사 세그먼트입니다.

    **전부 선택 필드로 둡니다.** 필수로 두면 빠진 키 하나가 요청 전체를 400으로 만들고,
    그 400은 그 회의의 요약을 재시도 없이 마감시킵니다. 없는 것은 아래에서 격리로 봅니다.
    """

    segment_id: Id | None = Field(
        default=None, description="근거가 된 전사 세그먼트 id (13자 TSID)"
    )
    sequence: int | None = Field(default=None, description="그 세그먼트의 노트 안 순번")
    role: Role | None = Field(default=None, description="근거의 역할")

    def to_domain(self) -> LedgerEvidence | None:
        """계약이 non-null로 정한 값이 하나라도 비면 `None`입니다.

        **기본값으로 메우지 않습니다.** 메우면 없는 근거가 있는 것처럼 보입니다.
        """
        role = _member(CitationRole, self.role)
        if self.segment_id is None or self.sequence is None or role is None:
            return None
        return LedgerEvidence(segment_id=self.segment_id, sequence=self.sequence, role=role)


class LedgerCandidateIn(Wire):
    """회의 중에 판정한 후보 하나입니다."""

    candidate_id: Id | None = Field(default=None, description="후보 id (13자 TSID)")
    revision: Revision | None = Field(
        default=None, description="이 후보의 revision. 내용이 바뀔 때마다 오릅니다"
    )
    kind: Kind | None = Field(default=None, description="후보의 유형")
    status: Status | None = Field(default=None, description="열려 있는지 닫혔는지")
    close_reason: Closing | None = Field(default=None, description="닫힌 사유. 열려 있으면 생략")
    content: LedgerContent | None = Field(default=None, description="후보 본문")
    evidence_links: list[LedgerEvidenceIn] = Field(
        default_factory=list, description="이 후보가 나온 전사 세그먼트"
    )
    created_sequence: int | None = Field(default=None, description="후보가 처음 생긴 순번")
    last_evidence_sequence: int | None = Field(default=None, description="마지막 근거의 순번")
    ai_semantic_revision_count: int | None = Field(
        default=None, description="AI가 의미를 고친 횟수"
    )
    """**렌더에 안 쓰지만 선언은 합니다.** `Wire`가 `extra="forbid"`라 server가 보내는 필드를
    하나라도 빠뜨리면 요청 전체가 400이고, 그 400은 그 회의의 요약을 마감시킵니다.
    """

    @property
    def keys_present(self) -> bool:
        """계약이 요구한 키가 이 후보와 그 근거에 다 있는가. **값은 안 봅니다.**"""
        return not _absent(self, CANDIDATE_REQUIRED) and not any(
            _absent(link, EVIDENCE_REQUIRED) for link in self.evidence_links
        )

    def to_domain(self) -> LedgerCandidate | None:
        """계약이 **non-null로 정한 값**이 하나라도 비면 `None`입니다.

        nullable인 것은 `closeReason`·`createdSequence`·`lastEvidenceSequence`·
        `aiSemanticRevisionCount`뿐입니다. 나머지에 `null`이 오거나 enum에 모르는 값이 오면
        그 원장은 우리가 모르는 규칙으로 만들어진 것이라 통째로 안 씁니다.
        """
        kind = _member(ProposalKind, self.kind)
        status = _member(ProposalStatus, self.status)
        if (
            self.candidate_id is None
            or kind is None
            or status is None
            or self.revision is None
            or self.content is None
        ):
            return None
        # **모르는 값과 `null` 은 다릅니다.** `null` 은 계약이 허용한 "닫히지 않았다" 이고,
        # 모르는 값은 우리가 모르는 규칙으로 닫혔다는 뜻이라 그 후보를 못 씁니다.
        close_reason = _member(CloseReason, self.close_reason)
        if self.close_reason is not None and close_reason is None:
            return None
        links = [link.to_domain() for link in self.evidence_links]
        if any(link is None for link in links):
            return None
        return LedgerCandidate(
            candidate_id=self.candidate_id,
            revision=self.revision,
            kind=kind,
            status=status,
            close_reason=close_reason,
            content=self.content,
            evidence=tuple(link for link in links if link is not None),
        )


class CandidateLedgerIn(Wire):
    """회의 중에 쌓인 후보 원장입니다.

    **필드가 통째로 없는 것과 `candidates`가 빈 것은 다릅니다.** 앞은 원장을 못 읽었거나
    아직 안 보내는 것이고, 뒤는 읽었는데 후보가 0건인 회의입니다.
    """

    snapshot_key: str | None = Field(
        default=None, description="이 원장이 어느 시점의 것인지 되짚는 값"
    )
    candidates: list[LedgerCandidateIn] = Field(default_factory=list, description="후보 전체")

    def to_domain(self) -> CandidateLedger | None:
        """후보 하나라도 값이 계약과 다르면 **원장 전체가 `None`**입니다."""
        built = [candidate.to_domain() for candidate in self.candidates]
        if any(candidate is None for candidate in built):
            return None
        return CandidateLedger(
            candidates=tuple(c for c in built if c is not None),
            snapshot_key=self.snapshot_key,
        )

    @property
    def keys_present(self) -> bool:
        """계약이 required로 정한 키가 원장과 후보에 다 왔는가."""
        return not _absent(self, LEDGER_REQUIRED) and all(
            candidate.keys_present for candidate in self.candidates
        )
