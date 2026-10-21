from collections.abc import Iterable

from heymoa.application.dto.note_reconnection import (
    AgendaLink,
    Group,
    Meeting,
    NoteReconnection,
    ProposalEnd,
    ProposalLink,
    ReconnectionResult,
    Scope,
)

__all__ = ["has_candidates", "validate_input", "validate_result"]


def validate_input(inputs: NoteReconnection) -> None:
    _unique(group.group_id for group in inputs.groups)
    _unique(meeting.note_id for meeting in inputs.meetings)
    meetings = {meeting.note_id: meeting for meeting in inputs.meetings}
    for meeting in inputs.meetings:
        _unique(proposal.proposal_id for proposal in meeting.proposals)
        _unique(agenda.agenda_id for agenda in meeting.agendas)
        if meeting.started_at.utcoffset() is None:
            raise ValueError("회의 시작 시각에는 시간대가 필요합니다")
        for proposal in meeting.proposals:
            _unique(evidence.sequence for evidence in proposal.evidence)
        for agenda in meeting.agendas:
            _unique(agenda.proposal_ids)
            if not set(agenda.proposal_ids) <= {p.proposal_id for p in meeting.proposals}:
                raise ValueError("안건의 명제가 생존 회의 입력에 없습니다")
    for group in inputs.groups:
        for scopes in (group.predecessors, group.successors):
            _unique(scope.note_id for scope in scopes)
            for scope in scopes:
                _validate_scope(scope, meetings)


def _validate_scope(scope: Scope, meetings: dict[str, Meeting]) -> None:
    meeting = meetings.get(scope.note_id)
    if meeting is None:
        raise ValueError("그룹의 회의가 생존 입력에 없습니다")
    _unique(scope.proposal_ids)
    _unique(scope.agenda_ids)
    if not set(scope.proposal_ids) <= {p.proposal_id for p in meeting.proposals}:
        raise ValueError("그룹 명제가 생존 입력에 없습니다")
    if not set(scope.agenda_ids) <= {a.agenda_id for a in meeting.agendas}:
        raise ValueError("그룹 안건이 생존 입력에 없습니다")


def has_candidates(inputs: NoteReconnection) -> bool:
    meetings = {meeting.note_id: meeting for meeting in inputs.meetings}
    return any(
        _earlier(source.note_id, target.note_id, meetings)
        and (
            bool(_proposals(source, meetings) and _proposals(target, meetings))
            or bool(source.agenda_ids and target.agenda_ids)
        )
        for group in inputs.groups
        for source in group.successors
        for target in group.predecessors
    )


def validate_result(inputs: NoteReconnection, result: ReconnectionResult) -> None:
    if (inputs.request_id, inputs.input_version) != (result.request_id, result.input_version):
        raise ValueError("재연결 결과의 요청 또는 입력 판이 다릅니다")
    if result.status == "FAILED":
        if result.groups or not result.error_code or not result.error_code.strip():
            raise ValueError("실패 결과에는 그룹 없이 실패 코드가 필요합니다")
        return
    if result.error_code is not None:
        raise ValueError("성공 결과에는 실패 코드를 지정할 수 없습니다")
    _unique(group.group_id for group in result.groups)
    groups = {group.group_id: group for group in inputs.groups}
    if {group.group_id for group in result.groups} != groups.keys():
        raise ValueError("성공 결과는 모든 요청 그룹을 정확히 한 번 포함해야 합니다")
    meetings = {meeting.note_id: meeting for meeting in inputs.meetings}
    for answer in result.groups:
        group = groups[answer.group_id]
        links = (*answer.meeting_links, *answer.conflicts)
        _unique((link.source, link.target) for link in links)
        _unique((link.source, link.target) for link in answer.agenda_links)
        for link in links:
            _validate_proposal_link(group, meetings, link)
        for agenda_link in answer.agenda_links:
            _validate_agenda_link(group, meetings, agenda_link)


def _validate_proposal_link(group: Group, meetings: dict[str, Meeting], link: ProposalLink) -> None:
    _proposal_end(link.source, group.successors, meetings)
    _proposal_end(link.target, group.predecessors, meetings)
    if not _earlier(link.source.note_id, link.target.note_id, meetings):
        raise ValueError("재연결은 엄격히 이전 회의로만 향해야 합니다")
    source = next(
        proposal
        for proposal in meetings[link.source.note_id].proposals
        if proposal.proposal_id == link.source.proposal_id
    )
    _unique(link.evidence_sequences)
    if not link.evidence_sequences or not set(link.evidence_sequences) <= {
        evidence.sequence for evidence in source.evidence
    }:
        raise ValueError("연결에는 source 명제의 생존 근거가 필요합니다")
    if not link.reason.strip():
        raise ValueError("연결의 판정 이유가 필요합니다")


def _proposal_end(
    end: ProposalEnd, scopes: tuple[Scope, ...], meetings: dict[str, Meeting]
) -> None:
    scope = next((scope for scope in scopes if scope.note_id == end.note_id), None)
    if scope is None or end.proposal_id not in _proposals(scope, meetings):
        raise ValueError("명제 연결이 그룹 범위를 벗어났습니다")
    if not any(
        proposal.proposal_id == end.proposal_id and proposal.revision == end.revision
        for proposal in meetings[end.note_id].proposals
    ):
        raise ValueError("명제 연결이 현재 revision과 다릅니다")


def _validate_agenda_link(group: Group, meetings: dict[str, Meeting], link: AgendaLink) -> None:
    for end, scopes in ((link.source, group.successors), (link.target, group.predecessors)):
        if not any(
            scope.note_id == end.note_id and end.agenda_id in scope.agenda_ids for scope in scopes
        ):
            raise ValueError("안건 연결이 확정 그룹 범위를 벗어났습니다")
    if not _earlier(link.source.note_id, link.target.note_id, meetings):
        raise ValueError("안건 연결은 엄격히 이전 회의로만 향해야 합니다")


def _proposals(scope: Scope, meetings: dict[str, Meeting]) -> set[str]:
    return set(scope.proposal_ids) | {
        proposal_id
        for agenda in meetings[scope.note_id].agendas
        if agenda.agenda_id in scope.agenda_ids
        for proposal_id in agenda.proposal_ids
    }


def _earlier(source: str, target: str, meetings: dict[str, Meeting]) -> bool:
    return source != target and meetings[target].started_at < meetings[source].started_at


def _unique[T](values: Iterable[T]) -> None:
    values = tuple(values)
    if len(values) != len(set(values)):
        raise ValueError("재연결 입력 또는 결과에 중복 항목이 있습니다")
