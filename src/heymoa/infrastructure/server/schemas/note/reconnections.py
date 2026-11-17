from dataclasses import asdict
from typing import Annotated, Literal

from pydantic import AwareDatetime, ConfigDict, Field, TypeAdapter

from heymoa.application.dto.note_reconnection import NoteReconnection, ReconnectionResult
from heymoa.domain.value_objects.proposals.proposal import ProposalKind, ProposalStatus
from heymoa.infrastructure.server.schemas.base import ServerBody
from heymoa.infrastructure.server.schemas.wire import NonNegativeInt64Wire, TsidWire

__all__ = ["ReconnectionInputBody", "ReconnectionResultBody"]

Version = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class _Evidence(ServerBody):
    sequence: NonNegativeInt64Wire
    text: str


class _Proposal(ServerBody):
    proposal_id: TsidWire
    revision: NonNegativeInt64Wire
    kind: ProposalKind
    content: str
    status: ProposalStatus
    evidence: list[_Evidence]


class _Agenda(ServerBody):
    agenda_id: TsidWire
    ordinal: Annotated[int, Field(strict=True, ge=0)]
    title: str
    proposal_ids: list[TsidWire]


class _Meeting(ServerBody):
    note_id: TsidWire
    started_at: AwareDatetime
    original_request_id: TsidWire | None
    proposals: list[_Proposal]
    agendas: list[_Agenda]


class _Scope(ServerBody):
    note_id: TsidWire
    proposal_ids: list[TsidWire]
    agenda_ids: list[TsidWire]


class _Group(ServerBody):
    group_id: TsidWire
    predecessors: list[_Scope]
    successors: list[_Scope]


class ReconnectionInputBody(ServerBody):
    request_id: TsidWire
    project_id: TsidWire
    input_version: Version
    groups: list[_Group]
    meetings: list[_Meeting]

    def to_input(self) -> NoteReconnection:
        return TypeAdapter(NoteReconnection).validate_python(self.model_dump(by_alias=False))

    @classmethod
    def from_input(cls, inputs: NoteReconnection) -> "ReconnectionInputBody":
        return cls.model_validate(asdict(inputs))


class _Output(ServerBody):
    model_config = ConfigDict(extra="forbid")


class _ProposalEnd(_Output):
    note_id: TsidWire
    proposal_id: TsidWire
    revision: NonNegativeInt64Wire


class _ProposalLink(_Output):
    source: _ProposalEnd
    target: _ProposalEnd
    kind: Literal["SUCCEEDS", "CONFLICTS_WITH", "SUPERSEDES", "CANCELS", "RESOLVES"]
    evidence_sequences: list[NonNegativeInt64Wire]
    reason: Annotated[str, Field(min_length=1)]


class _AgendaEnd(_Output):
    note_id: TsidWire
    agenda_id: TsidWire


class _AgendaLink(_Output):
    source: _AgendaEnd
    target: _AgendaEnd


class _GroupResult(_Output):
    group_id: TsidWire
    meeting_links: list[_ProposalLink]
    conflicts: list[_ProposalLink]
    agenda_links: list[_AgendaLink]


class ReconnectionResultBody(_Output):
    request_id: TsidWire
    input_version: Version
    status: Literal["SUCCEEDED", "FAILED"]
    groups: list[_GroupResult]
    error_code: str | None

    def to_result(self) -> ReconnectionResult:
        return TypeAdapter(ReconnectionResult).validate_python(self.model_dump(by_alias=False))

    @classmethod
    def from_result(cls, result: ReconnectionResult) -> "ReconnectionResultBody":
        return cls.model_validate(asdict(result))
